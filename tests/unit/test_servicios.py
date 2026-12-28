"""Pruebas unitarias de las reglas de negocio. El acceso a datos se sustituye con mocks."""
import json
import sqlite3
import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from app import servicios as s

ADMIN = {"id": 1, "rol": "admin"}
CAJERO = {"id": 2, "rol": "cajero"}


class Base(unittest.TestCase):
    def mock(self, nombre, **kw):
        parche = patch.object(s, nombre, **kw)
        self.addCleanup(parche.stop)
        return parche.start()

    def assertFalla(self, codigo, texto, funcion, *args):
        with self.assertRaises(s.ErrorOperacion) as ctx:
            funcion(*args)
        self.assertEqual(ctx.exception.codigo, codigo)
        self.assertIn(texto, str(ctx.exception.detalle))


class UtilidadesTest(Base):
    def test_ahora_usa_zona_de_guayaquil(self):
        self.assertTrue(s.ahora().endswith("-05:00"))

    def test_hash_usa_sal_distinta(self):
        self.assertNotEqual(s.hash_clave("una clave larga"), s.hash_clave("una clave larga"))

    def test_registro_inexistente_es_404(self):
        self.mock("uno", return_value=None)
        self.assertFalla(404, "producto 9 no existe", s.registro, "db", "producto", 9)

    def test_auditar_guarda_usuario_operacion_y_motivo(self):
        insertar = self.mock("insertar")
        self.mock("ahora", return_value="F")
        s.auditar("db", ADMIN, "devolucion", 7, "dañado")
        insertar.assert_called_once_with("db", "auditoria", usuario_id=1, fecha="F",
                                         operacion="devolucion", registro="7", motivo="dañado")


class LoteStockTest(Base):
    def test_lote_nuevo_se_inserta(self):
        self.mock("uno", return_value=None)
        insertar = self.mock("insertar", return_value=5)
        self.assertEqual(s.lote("db", 1, "L1", "2027-01-01"), 5)
        insertar.assert_called_once_with("db", "lote", producto_id=1, codigo="L1", vence="2027-01-01")

    def test_lote_existente_exige_mismo_vencimiento(self):
        self.mock("uno", return_value={"id": 3, "vence": "2027-01-01"})
        self.assertEqual(s.lote("db", 1, "L1", "2027-01-01"), 3)
        self.assertFalla(409, "vencimiento", s.lote, "db", 1, "L1", "2027-02-01")

    def test_mover_stock_permite_dejar_saldo_en_cero(self):
        self.mock("registro", return_value={"saldo": 4, "codigo": "L1"})
        editar, insertar = self.mock("editar"), self.mock("insertar")
        self.mock("ahora", return_value="F")
        s.mover_stock("db", ADMIN, 8, -4, venta_id=2)
        editar.assert_called_once_with("db", "lote", 8, saldo=0)
        insertar.assert_called_once_with("db", "kardex", lote_id=8, usuario_id=1, fecha="F",
                                         cantidad=-4, venta_id=2)

    def test_mover_stock_rechaza_saldo_negativo_sin_escribir(self):
        self.mock("registro", return_value={"saldo": 4, "codigo": "L1"})
        editar, insertar = self.mock("editar"), self.mock("insertar")
        self.assertFalla(409, "Saldo insuficiente", s.mover_stock, "db", ADMIN, 8, -5)
        editar.assert_not_called()
        insertar.assert_not_called()


class RecepcionTest(Base):
    def setUp(self):
        self.pedido = {"estado": "enviado", "proveedor_id": 4,
                       "lineas": [{"id": 10, "producto_id": 1, "pendientes": 5}]}
        self.mock("pedido_detalle", return_value=self.pedido)
        self.mock("insertar", return_value=99)
        self.registro = self.mock("registro", return_value={"id": 1, "perecedero": 0})
        self.lote = self.mock("lote", return_value=7)
        self.mover = self.mock("mover_stock")
        self.editar = self.mock("editar")
        self.mock("auditar")

    def datos(self, cantidad=5, linea=10, lote=None, vence=None):
        return NS(documento="R1", fecha=date(2026, 12, 1),
                  lineas=[NS(pedido_linea_id=linea, cantidad=cantidad, lote=lote, vence=vence)])

    def test_recepcion_completa_marca_recibido(self):
        self.assertEqual(s.recibir("db", ADMIN, 3, self.datos())["id"], 99)
        self.editar.assert_called_once_with("db", "pedido", 3, estado="recibido")
        self.lote.assert_called_once_with("db", 1, "_general", None)
        self.mover.assert_called_once_with("db", ADMIN, 7, 5, recepcion_id=99)

    def test_recepcion_menor_marca_parcial(self):
        s.recibir("db", ADMIN, 3, self.datos(cantidad=2))
        self.editar.assert_called_once_with("db", "pedido", 3, estado="parcial")

    def test_estado_borrador_no_admite_recepcion(self):
        self.pedido["estado"] = "borrador"
        self.assertFalla(409, "no admite", s.recibir, "db", ADMIN, 3, self.datos())
        self.mover.assert_not_called()

    def test_rechaza_exceso_y_linea_ajena(self):
        for datos in (self.datos(cantidad=6), self.datos(linea=11)):
            with self.subTest(datos=datos):
                self.assertFalla(409, "supera lo pendiente", s.recibir, "db", ADMIN, 3, datos)
        self.mover.assert_not_called()

    def test_perecedero_exige_lote_y_vencimiento(self):
        self.registro.return_value = {"id": 1, "perecedero": 1}
        self.assertFalla(409, "exige lote", s.recibir, "db", ADMIN, 3, self.datos())

    def test_lote_sin_vencimiento_se_rechaza(self):
        self.assertFalla(409, "juntos", s.recibir, "db", ADMIN, 3, self.datos(lote="L1"))


class PermisosTest(Base):
    def test_turno_abierto_del_propio_cajero(self):
        turno = {"usuario_id": 2, "estado": "abierto"}
        self.mock("registro", return_value=turno)
        self.assertEqual(s.turno_abierto("db", CAJERO, 1), turno)

    def test_turno_de_otro_usuario_es_403_salvo_admin(self):
        self.mock("registro", return_value={"usuario_id": 50, "estado": "abierto"})
        self.assertFalla(403, "otro usuario", s.turno_abierto, "db", CAJERO, 1)
        self.assertEqual(s.turno_abierto("db", ADMIN, 1)["usuario_id"], 50)

    def test_turno_cerrado(self):
        self.mock("registro", return_value={"usuario_id": 2, "estado": "cerrado"})
        self.assertFalla(409, "cerrado", s.turno_abierto, "db", CAJERO, 1)

    def test_venta_por_clave(self):
        uno = self.mock("uno", return_value=None)
        self.assertFalla(404, "no encontrada", s.venta_por_clave, "db", CAJERO, "x")
        uno.return_value = {"cajero_id": 50}
        self.assertFalla(403, "otro cajero", s.venta_por_clave, "db", CAJERO, "x")
        self.assertEqual(s.venta_por_clave("db", ADMIN, "x"), {"cajero_id": 50})

    def test_compra_pendiente(self):
        self.assertEqual(s.compra_pendiente({"estado": "pendiente", "borrador": '{"a":1}'}), {"a": 1})
        self.assertFalla(409, "pendiente", s.compra_pendiente, {"estado": "confirmada"})


class CotizarTest(Base):
    PRODUCTO = {"nombre": "Agua", "codigo": "A1", "categoria": "Bebidas", "activo": 1,
                "precio": 115, "impuesto": "15"}

    def setUp(self):
        self.producto = dict(self.PRODUCTO)
        self.mock("ahora", return_value="2026-12-26T10:00:00-05:00")
        self.mock("registro", return_value=self.producto)
        self.lotes = self.mock("lotes_vendibles", return_value=[{"saldo": 3}, {"saldo": 2}])
        self.promo = self.mock("uno", return_value=None)

    def venta(self, lineas=None, **extra):
        lineas = [{"producto_id": 1, "cantidad": 2}] if lineas is None else lineas
        return {"estado": "pendiente", "borrador": json.dumps({"lineas": lineas, **extra})}

    def test_impuesto_incluido_en_el_precio(self):
        r = s.cotizar("db", self.venta())
        self.assertEqual(r["total"], 230)
        self.assertEqual(r["lineas"][0]["impuesto"], 30)
        self.assertEqual(r["lineas"][0]["descuento"], 0)

    def test_promocion_redondea_media_unidad_hacia_arriba(self):
        self.promo.return_value = {"porcentaje": "15"}  # 230 * 15 % = 34.5
        linea = s.cotizar("db", self.venta())["lineas"][0]
        self.assertEqual((linea["descuento"], linea["total"]), (35, 195))

    def test_descuento_manual_prevalece_sobre_promocion(self):
        self.promo.return_value = {"porcentaje": "15"}
        self.assertEqual(s.cotizar("db", self.venta(descuentos={"1": "50"}))["total"], 115)

    def test_stock_exacto_es_suficiente_y_uno_mas_no(self):
        self.assertTrue(s.cotizar("db", self.venta([{"producto_id": 1, "cantidad": 5}])))
        self.assertFalla(409, "Stock insuficiente", s.cotizar, "db",
                         self.venta([{"producto_id": 1, "cantidad": 6}]))

    def test_venta_vacia(self):
        self.assertFalla(409, "al menos un producto", s.cotizar, "db", self.venta([]))

    def test_producto_repetido(self):
        linea = {"producto_id": 1, "cantidad": 1}
        self.assertFalla(409, "Agrupe", s.cotizar, "db", self.venta([linea, linea]))

    def test_producto_inactivo(self):
        self.producto["activo"] = 0
        self.assertFalla(409, "inactivo", s.cotizar, "db", self.venta())


class ConfirmarTest(Base):
    def setUp(self):
        self.venta = {"id": 5, "estado": "pendiente", "turno_id": 1, "cliente_id": None, "cajero_id": 2}
        linea = {"producto_id": 1, "cantidad": 4, "total": 1000}
        self.mock("venta_por_clave", return_value=self.venta)
        self.mock("turno_abierto")
        self.mock("cotizar", return_value={"total": 1000, "lineas": [linea]})
        config = {"medios": '["efectivo","tarjeta"]', "serie": "INT", "local": "L"}
        self.mock("registro", side_effect=lambda db, tabla, id:
                  config if tabla == "configuracion" else {"nombre": "Ana", "nombres": "Cli"})
        self.insertar = self.mock("insertar", return_value=30)
        self.mock("lotes_vendibles", return_value=[{"id": 1, "saldo": 3}, {"id": 2, "saldo": 9}])
        self.mover = self.mock("mover_stock")
        self.editar = self.mock("editar")
        self.mock("auditar")
        self.comprobante = self.mock("comprobante", return_value={"ok": True})

    def datos(self, total="10.00", pagos=None):
        return NS(total=Decimal(total), pagos=pagos or [self.pago()])

    def pago(self, medio="efectivo", aplicado="10.00", entregado="10.00", referencia=None):
        return NS(medio=medio, aplicado=Decimal(aplicado),
                  entregado=None if entregado is None else Decimal(entregado), referencia=referencia)

    def falla(self, texto, datos):
        self.assertFalla(409, texto, s.confirmar, "db", CAJERO, "k", datos)
        self.mover.assert_not_called()
        self.editar.assert_not_called()

    def test_consume_lotes_en_orden_y_confirma(self):
        self.assertEqual(s.confirmar("db", CAJERO, "k", self.datos()), {"ok": True})
        self.assertEqual([c.args[2:] for c in self.mover.call_args_list], [(1, -3), (2, -1)])
        self.assertEqual(self.editar.call_args.kwargs["estado"], "confirmada")
        self.assertEqual(self.editar.call_args.kwargs["total"], 1000)
        self.assertIsNone(self.editar.call_args.kwargs["cliente_nombre"])

    def test_guarda_nombre_del_cliente_y_pago_con_tarjeta(self):
        self.venta["cliente_id"] = 4
        s.confirmar("db", CAJERO, "k", self.datos(pagos=[self.pago("tarjeta", entregado=None, referencia="R1")]))
        self.assertEqual(self.editar.call_args.kwargs["cliente_nombre"], "Cli")

    def test_repetir_venta_confirmada_no_duplica_efectos(self):
        self.venta["estado"] = "confirmada"
        self.assertEqual(s.confirmar("db", CAJERO, "k", self.datos()), {"ok": True})
        self.insertar.assert_not_called()
        self.mover.assert_not_called()

    def test_total_desactualizado(self):
        self.falla("nuevo total", self.datos(total="9.00"))

    def test_pagos_no_suman_total(self):
        self.falla("deben sumar", self.datos(pagos=[self.pago(aplicado="9.00")]))

    def test_medio_deshabilitado(self):
        self.falla("deshabilitado", self.datos(pagos=[self.pago("transferencia", entregado=None, referencia="R")]))

    def test_efectivo_insuficiente(self):
        for entregado in ("9.99", None):
            with self.subTest(entregado=entregado):
                self.falla("insuficiente", self.datos(pagos=[self.pago(entregado=entregado)]))

    def test_pago_externo_sin_referencia(self):
        self.falla("referencia", self.datos(pagos=[self.pago("tarjeta", entregado=None)]))


class ComprobanteTest(Base):
    def test_cambio_solo_considera_efectivo(self):
        pagos = [{"medio": "efectivo", "aplicado": 150, "entregado": 200},
                 {"medio": "tarjeta", "aplicado": 100, "entregado": None}]
        self.mock("filas", side_effect=[["linea"], pagos])
        venta = dict.fromkeys(("serie", "fecha", "total", "local", "cajero_nombre", "cliente_nombre", "estado"), "x")
        r = s.comprobante("db", {**venta, "id": 12, "borrador": "secreto"})
        self.assertEqual((r["numero"], r["cambio"], r["lineas"]), (12, 50, ["linea"]))
        self.assertNotIn("borrador", r)


class DevolverTest(Base):
    """Línea vendida: 3 unidades por 100 centavos, 2 del lote 1 y 1 del lote 2."""

    def setUp(self):
        self.previas = 0
        self.mock("turno_abierto")
        self.mock("insertar", return_value=40)
        self.mock("registro", side_effect=lambda db, tabla, id:
                  {"id": 6, "venta_id": 5, "cantidad": 3, "total": 100} if tabla == "venta_linea" else {"id": 40})
        self.mock("uno", side_effect=lambda *a: {"n": self.previas})
        self.mock("filas", return_value=[{"lote_id": 1, "unidades": 2}, {"lote_id": 2, "unidades": 1}])
        self.mover = self.mock("mover_stock")
        self.editar = self.mock("editar")
        self.arqueo = self.mock("arqueo", return_value={"esperado": 1000})
        self.mock("auditar")
        self.venta = {"id": 5, "estado": "confirmada"}

    def datos(self, cantidad=1, apta=True, medio="efectivo"):
        return NS(turno_id=1, medio=medio, motivo="m",
                  lineas=[NS(venta_linea_id=6, cantidad=cantidad, apta=apta)])

    def devuelto(self, previas, cantidad=1):
        self.previas = previas
        s.devolver("db", ADMIN, self.venta, self.datos(cantidad))
        return self.editar.call_args.kwargs["total"]

    def test_devoluciones_parciales_suman_el_total_original(self):
        self.assertEqual([self.devuelto(0), self.devuelto(1), self.devuelto(2)], [33, 34, 33])

    def test_repone_en_los_lotes_originales(self):
        self.devuelto(1, 2)
        self.assertEqual([c.args[2:] for c in self.mover.call_args_list], [(1, 1), (2, 1)])

    def test_producto_no_apto_no_vuelve_al_stock(self):
        s.devolver("db", ADMIN, self.venta, self.datos(apta=False))
        self.mover.assert_not_called()

    def test_no_supera_la_cantidad_vendida(self):
        self.previas = 2
        self.assertFalla(409, "superior", s.devolver, "db", ADMIN, self.venta, self.datos(2))

    def test_venta_sin_confirmar(self):
        self.assertFalla(409, "no está confirmada", s.devolver, "db", ADMIN,
                         {"id": 5, "estado": "pendiente"}, self.datos())

    def test_linea_de_otra_venta(self):
        self.assertFalla(409, "no pertenece", s.devolver, "db", ADMIN,
                         {"id": 8, "estado": "confirmada"}, self.datos())

    def test_efectivo_insuficiente_solo_bloquea_efectivo(self):
        self.arqueo.return_value = {"esperado": 0}
        self.assertFalla(409, "reembolso", s.devolver, "db", ADMIN, self.venta, self.datos())
        s.devolver("db", ADMIN, self.venta, self.datos(medio="tarjeta"))


class ConsultasTest(Base):
    def test_pedido_detalle_agrega_lineas(self):
        self.mock("registro", return_value={"id": 1})
        filas = self.mock("filas", return_value=[{"id": 2}])
        self.assertEqual(s.pedido_detalle(MagicMock(), 1), {"id": 1, "lineas": [{"id": 2}]})
        self.assertEqual(filas.call_args.args[-1], 1)

    def test_lotes_vendibles_filtra_con_la_fecha_de_hoy(self):
        self.mock("ahora", return_value="2026-12-26T10:00:00-05:00")
        filas = self.mock("filas", return_value=[])
        s.lotes_vendibles("db", 1)
        self.assertEqual(filas.call_args.args[2:], (1, "2026-12-26"))


class LotesSqlTest(unittest.TestCase):
    """El orden y el filtro de lotes viven en el SQL, por eso se ejecutan sobre SQLite en memoria."""

    def test_vence_primero_sale_primero_y_excluye_vencidos_y_vacios(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE lote(id INTEGER, producto_id INTEGER, saldo INTEGER, vence TEXT);
            INSERT INTO lote VALUES (1,1,5,NULL), (2,1,5,'2026-12-26'), (3,1,5,'2027-03-01'),
                (4,1,5,'2026-12-25'), (5,1,0,'2027-01-01'), (6,2,5,'2027-01-01');
        """)
        with patch.object(s, "ahora", return_value="2026-12-26T10:00:00-05:00"):
            self.assertEqual([x["id"] for x in s.lotes_vendibles(db, 1)], [2, 3, 1])


if __name__ == "__main__":
    unittest.main()
