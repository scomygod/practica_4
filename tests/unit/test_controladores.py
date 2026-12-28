"""Controladores probados como funciones: base de datos y servicios sustituidos con mocks."""
import hashlib
from contextlib import nullcontext
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app import controladores as c, modelos as m, servicios as s

ADMIN = {"id": 1, "nombre": "jefe", "rol": "admin"}
CAJERO = {"id": 2, "nombre": "ana", "rol": "cajero"}
HOY = date(2026, 12, 26)


@pytest.fixture
def db():
    conexion = MagicMock(name="db")
    with patch.object(c, "transaccion", return_value=nullcontext(conexion)):
        yield conexion


@pytest.fixture
def repo(db):
    """Sustituye las funciones de repositorio usadas por los controladores."""
    nombres = ("uno", "filas", "insertar", "editar")
    mocks = {n: patch.object(c, n).start() for n in nombres}
    mocks["registro"] = patch.object(c.s, "registro").start()
    mocks["auditar"] = patch.object(c.s, "auditar").start()
    mocks["turno"] = patch.object(c.s, "turno_abierto").start()
    mocks["arqueo"] = patch.object(c.s, "arqueo", return_value={"esperado": 500}).start()
    mocks["insertar"].return_value = 10
    yield mocks
    patch.stopall()


def error(funcion, *args, **kwargs):
    with pytest.raises(s.ErrorOperacion) as info:
        funcion(*args, **kwargs)
    return info.value


# --- Sesiones y permisos ---

def autenticar(*roles):
    return c.sesion(*roles).dependency


def test_sesion_sin_credenciales():
    assert error(autenticar("admin"), None).codigo == 401


@pytest.mark.parametrize("encontrado,codigo", [(None, 401), (CAJERO, 403)])
def test_sesion_invalida_o_sin_permiso(repo, encontrado, codigo):
    repo["uno"].return_value = encontrado
    assert error(autenticar("admin"), MagicMock(credentials="t")).codigo == codigo


def test_sesion_valida_renueva_actividad(db, repo):
    repo["uno"].return_value = ADMIN
    with patch.object(c.time, "time", return_value=5000):
        assert autenticar("admin")(MagicMock(credentials="t")) == ADMIN
    assert repo["uno"].call_args.args[2:] == (hashlib.sha256(b"t").hexdigest(), 4100)
    assert db.execute.call_args.args[1][0] == 5000


def cuenta(**cambios):
    return {"id": 1, "activo": 1, "bloqueo": 0, "fallos": 0, "clave": "h", "rol": "admin", **cambios}


def acceder(repo, cuenta_bd, correcta):
    repo["uno"].return_value = cuenta_bd
    with patch.object(c.s, "validar_clave", return_value=correcta), patch.object(c.time, "time", return_value=1000):
        return c.acceder(m.Acceso(nombre="a", clave="x"))


def test_acceso_correcto(db, repo):
    r = acceder(repo, cuenta(fallos=3), True)
    assert r["rol"] == "admin" and r["access_token"]
    assert repo["editar"].call_args.kwargs == {"fallos": 0, "bloqueo": 0}


@pytest.mark.parametrize("fallos,codigo,bloqueo", [(0, 401, 0), (3, 401, 0), (4, 423, 1900)])
def test_quinto_fallo_bloquea(repo, fallos, codigo, bloqueo):
    assert error(acceder, repo, cuenta(fallos=fallos), False).codigo == codigo
    assert repo["editar"].call_args.kwargs == {"fallos": fallos + 1, "bloqueo": bloqueo}


def test_bloqueo_vencido_reinicia_el_contador(repo):
    assert error(acceder, repo, cuenta(fallos=5, bloqueo=999), False).codigo == 401
    assert repo["editar"].call_args.kwargs["fallos"] == 1


@pytest.mark.parametrize("encontrada,codigo", [
    (None, 401), (cuenta(activo=0), 401), (cuenta(bloqueo=1001), 423)])
def test_acceso_rechazado(repo, encontrada, codigo):
    assert error(acceder, repo, encontrada, True).codigo == codigo
    repo["insertar"].assert_not_called()


# --- Usuarios y configuración ---

def usuario(**cambios):
    return m.Usuario(**{"nombre": "n", "rol": "cajero", "clave": "Clave segura 123", **cambios})


def test_crear_usuario_guarda_hash(repo):
    assert c.crear_usuario(usuario(), ADMIN) == {"id": 10}
    assert repo["insertar"].call_args.kwargs["clave"] != "Clave segura 123"


def test_crear_usuario_sin_clave(repo):
    assert "contraseña" in error(c.crear_usuario, usuario(clave=None), ADMIN).detalle


def test_modificar_usuario_cierra_sus_sesiones(db, repo):
    assert c.modificar_usuario(5, usuario(clave=None), ADMIN) == {"id": 5}
    assert "clave" not in repo["editar"].call_args.kwargs
    db.execute.assert_called_once_with("DELETE FROM sesion WHERE usuario_id=?", (5,))


def test_admin_no_puede_desactivarse(repo):
    error(c.modificar_usuario, 1, usuario(rol="admin", activo=False), ADMIN)
    repo["editar"].assert_not_called()


def test_listar_usuarios_y_auditoria(repo):
    repo["filas"].return_value = ["x"]
    assert c.usuarios(ADMIN) == ["x"]
    assert c.auditoria(u=ADMIN) == ["x"]


def test_configuracion(repo):
    repo["registro"].return_value = {"id": 1, "medios": '["efectivo"]', "tasas": "[0]"}
    assert c.configuracion(ADMIN) == {"id": 1, "medios": ["efectivo"], "tasas": [0]}
    c.actualizar_configuracion(m.Configuracion(local="L", serie="S", medios=["tarjeta"], tasas=[15]), ADMIN)
    assert repo["editar"].call_args.kwargs["tasas"] == '["15"]'


# --- Catálogo ---

def producto(**cambios):
    return m.Producto(**{"codigo": "A", "barras": "1", "nombre": "Agua", "categoria": "B",
                         "precio": "2.50", **cambios})


def test_crear_producto_guarda_centavos(repo):
    repo["registro"].return_value = {"tasas": '["0"]'}
    assert c.crear_producto(producto(), ADMIN) == {"id": 10}
    assert repo["insertar"].call_args.kwargs["precio"] == 250


def test_producto_con_tasa_no_configurada(repo):
    repo["registro"].return_value = {"tasas": '["0"]'}
    assert "tasa" in error(c.crear_producto, producto(impuesto=15), ADMIN).detalle


@pytest.mark.parametrize("lote,permitido", [(None, True), ({"id": 1}, False)])
def test_cambiar_control_por_lote_exige_saldo_cero(repo, lote, permitido):
    repo["registro"].side_effect = [{"tasas": '["0"]'}, {"perecedero": 0}]
    repo["uno"].return_value = lote
    if permitido:
        assert c.actualizar_producto(3, producto(perecedero=True), ADMIN) == {"id": 3}
    else:
        error(c.actualizar_producto, 3, producto(perecedero=True), ADMIN)
        repo["editar"].assert_not_called()


@pytest.mark.parametrize("usuario_,ve_costo", [(ADMIN, True), (CAJERO, False)])
def test_cajero_no_ve_el_costo(repo, usuario_, ve_costo):
    repo["filas"].return_value = [{"stock": 1, "minimo": 1, "costo": 9}]
    fila = c.productos(u=usuario_)[0]
    assert fila["bajo_minimo"] is True
    assert ("costo" in fila) is ve_costo


def test_etiqueta(repo):
    repo["registro"].return_value = {"nombre": "Agua", "precio": 250, "codigo": "A", "barras": "123"}
    with patch.object(c, "pdf", return_value=b"%PDF") as generar:
        assert c.etiqueta(1, ADMIN).body == b"%PDF"
    generar.assert_called_once_with("Agua", ["USD 2.50", "A"], "123")


def promo(inicio=1, fin=2, producto_id=3, zona=timezone.utc):
    return m.Promocion(producto_id=producto_id, porcentaje=10,
                       inicio=datetime(2027, 1, inicio, tzinfo=zona), fin=datetime(2027, 1, fin, tzinfo=zona))


def test_promocion_se_guarda_en_hora_local(repo):
    repo["uno"].return_value = None
    assert c.promocion(3, promo(), ADMIN) == {"id": 10}
    assert repo["insertar"].call_args.kwargs["inicio"] == "2026-12-31T19:00:00-05:00"


@pytest.mark.parametrize("datos", [promo(producto_id=4), promo(fin=1), promo(zona=None)])
def test_promocion_invalida(repo, datos):
    error(c.promocion, 3, datos, ADMIN)
    repo["insertar"].assert_not_called()


def test_promocion_superpuesta(repo):
    repo["uno"].return_value = {"id": 1}
    assert "superpuesta" in error(c.promocion, 3, promo(), ADMIN).detalle


# --- Compras e inventario ---

def test_proveedores(repo):
    datos = m.Proveedor(identificacion="1", nombre="P")
    assert c.crear_proveedor(datos, ADMIN) == {"id": 10}
    assert c.modificar_proveedor(4, datos, ADMIN) == {"id": 4}
    repo["filas"].return_value = []
    assert c.proveedores("x", ADMIN) == []
    assert repo["filas"].call_args.args[2:] == ("%x%", "%x%")


def pedido():
    return m.Pedido(numero="P1", proveedor_id=1, fecha=HOY,
                    lineas=[{"producto_id": 2, "cantidad": 3, "costo": "1.25"}])


def test_crear_pedido(repo):
    repo["registro"].return_value = {"activo": 1}
    with patch.object(c.s, "pedido_detalle", return_value={"id": 10}):
        assert c.crear_pedido(pedido(), ADMIN) == {"id": 10}
    assert repo["insertar"].call_args.kwargs["costo"] == 125


def test_pedido_con_proveedor_inactivo(repo):
    repo["registro"].return_value = {"activo": 0}
    assert "Proveedor" in error(c.crear_pedido, pedido(), ADMIN).detalle


@pytest.mark.parametrize("estado,accion,nuevo", [
    ("borrador", "enviar", "enviado"), ("borrador", "cancelar", "cancelado"),
    ("enviado", "cancelar", "cancelado"), ("enviado", "enviar", None), ("recibido", "cancelar", None)])
def test_transiciones_de_pedido(repo, estado, accion, nuevo):
    repo["registro"].return_value = {"estado": estado}
    with patch.object(c.s, "pedido_detalle"):
        if nuevo:
            c.cambiar_pedido(1, accion, ADMIN)
            assert repo["editar"].call_args.kwargs == {"estado": nuevo}
        else:
            error(c.cambiar_pedido, 1, accion, ADMIN)
            repo["editar"].assert_not_called()


def test_consultas_de_compras(repo):
    repo["filas"].return_value = [{"id": 1}]
    with patch.object(c.s, "pedido_detalle", return_value="detalle"):
        assert c.pedido(1, ADMIN) == "detalle"
        assert c.pedidos(u=ADMIN) == ["detalle"]
    repo["filas"].side_effect = [[{"id": 1}], ["linea"]]
    assert c.recepciones(u=ADMIN) == [{"id": 1, "lineas": ["linea"]}]


def test_recepcion_delega_en_el_servicio(db):
    with patch.object(c.s, "recibir", return_value="ok") as recibir:
        assert c.recepcion(1, "datos", ADMIN) == "ok"
    recibir.assert_called_once_with(db, ADMIN, 1, "datos")


def test_consultas_de_inventario(repo):
    repo["filas"].return_value = ["fila"]
    assert c.kardex(1, ADMIN) == ["fila"]
    assert c.lotes(1, ADMIN) == ["fila"]
    assert c.ajustes(ADMIN) == ["fila"]
    assert c.ubicacion(1, "Percha 2", ADMIN) == {"id": 1}
    assert repo["editar"].call_args.kwargs == {"ubicacion": "Percha 2"}


def test_solicitar_ajuste(repo):
    datos = dict(lote_id=1, motivo="m", evidencia="e")
    assert c.solicitar_ajuste(m.Ajuste(diferencia=-1, **datos), ADMIN) == {"id": 10}
    error(c.solicitar_ajuste, m.Ajuste(diferencia=0, **datos), ADMIN)


def test_aprobar_ajuste_una_sola_vez(db, repo):
    repo["registro"].return_value = {"aprueba_id": None, "lote_id": 2, "diferencia": -1, "motivo": "m"}
    with patch.object(c.s, "mover_stock") as mover:
        c.aprobar_ajuste(7, ADMIN)
        mover.assert_called_once_with(db, ADMIN, 2, -1, ajuste_id=7)
        repo["registro"].return_value = {"aprueba_id": 1}
        error(c.aprobar_ajuste, 7, ADMIN)
        mover.assert_called_once()


# --- Clientes y caja ---

def test_clientes_e_historial_limitado_al_cajero(repo):
    assert c.crear_cliente(m.Cliente(identificacion="1", nombres="C"), CAJERO) == {"id": 10}
    repo["filas"].return_value = []
    assert c.clientes("c", CAJERO) == []
    c.historial(3, CAJERO)
    assert repo["filas"].call_args.args[2:] == (3, 2)
    c.historial(3, ADMIN)
    assert repo["filas"].call_args.args[2:] == (3,)


def test_turnos(repo):
    repo["registro"].return_value = {"id": 10}
    assert c.abrir_turno(m.Apertura(caja="C1", fondo="10"), CAJERO) == {"id": 10}
    assert repo["insertar"].call_args.kwargs["fondo"] == 1000
    repo["filas"].return_value = []
    assert c.turnos(CAJERO) == []
    assert c.arqueo(1, CAJERO) == {"esperado": 500}


def mover_caja(tipo, valor, usuario_):
    return c.movimiento(1, tipo, m.Movimiento(valor=valor, concepto="c"), usuario_)


def test_movimientos_de_caja(repo):
    assert mover_caja("ingreso", "1", CAJERO) == {"id": 10}
    assert repo["insertar"].call_args.kwargs["autoriza_id"] is None
    assert mover_caja("retiro", "5", ADMIN) == {"id": 10}
    assert repo["insertar"].call_args.kwargs["autoriza_id"] == 1
    assert error(mover_caja, "retiro", "1", CAJERO).codigo == 403
    assert "insuficiente" in error(mover_caja, "retiro", "5.01", ADMIN).detalle


def test_cierre_calcula_la_diferencia(repo):
    repo["registro"].return_value = {"id": 10}
    r = c.cerrar(1, m.Cierre(contado="4.00"), CAJERO)
    assert r["totales"] == {"esperado": 500}
    assert repo["insertar"].call_args.kwargs["diferencia"] == -100
    assert repo["editar"].call_args.kwargs == {"estado": "cerrado"}


def test_reabrir_solo_turnos_cerrados(repo):
    repo["registro"].return_value = {"estado": "cerrado"}
    c.reabrir(1, m.Motivo(motivo="m"), ADMIN)
    assert repo["editar"].call_args.kwargs == {"estado": "abierto"}
    repo["registro"].return_value = {"estado": "abierto"}
    error(c.reabrir, 1, m.Motivo(motivo="m"), ADMIN)


# --- Ventas ---

def borrador(turno=1, cliente=4):
    return m.Borrador(turno_id=turno, cliente_id=cliente, lineas=[{"producto_id": 2, "cantidad": 1}])


def venta(**cambios):
    return {"id": 8, "turno_id": 1, "estado": "pendiente", "borrador": '{"lineas":[{"producto_id":2}]}', **cambios}


def test_guardar_borrador_nuevo(repo):
    repo["uno"].return_value = None
    assert c.guardar_borrador("k", borrador(), CAJERO)["estado"] == "pendiente"
    assert repo["insertar"].call_args.kwargs["cajero_id"] == 2


def test_guardar_borrador_existente(repo):
    repo["uno"].return_value = {"id": 8}
    with patch.object(c.s, "venta_por_clave", return_value=venta()):
        c.guardar_borrador("k", borrador(cliente=None), CAJERO)
        repo["editar"].assert_called_once()
        assert "otro turno" in error(c.guardar_borrador, "k", borrador(turno=2), CAJERO).detalle
    repo["insertar"].assert_not_called()


@pytest.mark.parametrize("estado", ["pendiente", "confirmada"])
def test_estado_de_venta(repo, estado):
    with patch.object(c.s, "venta_por_clave", return_value=venta(estado=estado)), \
         patch.object(c.s, "comprobante", return_value="comprobante"):
        r = c.estado_venta("k", CAJERO)
    assert (r == "comprobante") if estado == "confirmada" else (r["borrador"]["lineas"])


def test_total_confirmacion_y_descarte(db, repo):
    with patch.object(c.s, "venta_por_clave", return_value=venta()), \
         patch.object(c.s, "cotizar", return_value="total"), \
         patch.object(c.s, "confirmar", return_value="hecha") as confirmar:
        assert c.total_venta("k", CAJERO) == "total"
        assert c.confirmacion("k", "datos", CAJERO) == "hecha"
        assert c.descartar("k", CAJERO) == {"estado": "descartada"}
    confirmar.assert_called_once_with(db, CAJERO, "k", "datos")


def test_descuento_manual(repo):
    with patch.object(c.s, "venta_por_clave", return_value=venta()), patch.object(c.s, "cotizar"):
        c.descuento("k", m.Descuento(producto_id=2, porcentaje=5), ADMIN)
        assert '"descuentos": {"2": "5"}' in repo["editar"].call_args.kwargs["borrador"]
        error(c.descuento, "k", m.Descuento(producto_id=9, porcentaje=5), ADMIN)


def test_listar_ventas(repo):
    repo["filas"].return_value = []
    assert c.ventas(u=CAJERO) == []


COMPROBANTE = {"local": "L", "fecha": "F", "cajero_nombre": "Ana", "cliente_nombre": None, "serie": "S",
               "numero": 1, "total": 250, "cambio": 50, "pagos": [{"medio": "efectivo", "aplicado": 250}],
               "lineas": [{"nombre": "Agua", "cantidad": 1, "precio": 250, "descuento": 0, "impuesto": 0, "total": 250}]}


def test_comprobante_pdf(repo):
    with patch.object(c.s, "venta_por_clave", return_value=venta(estado="confirmada")), \
         patch.object(c.s, "comprobante", return_value=COMPROBANTE), \
         patch.object(c, "pdf", return_value=b"%PDF") as generar:
        c.comprobante("k", CAJERO)
    titulo, lineas, _ = generar.call_args.args
    assert titulo == "Comprobante interno S-1"
    assert "Cliente: Consumidor no identificado" in lineas
    assert lineas[-2:] == ["Total: USD 2.50", "Cambio: USD 0.50"]


def test_comprobante_de_venta_pendiente(repo):
    with patch.object(c.s, "venta_por_clave", return_value=venta()):
        error(c.comprobante, "k", CAJERO)


def test_devolucion_delega_en_el_servicio(db):
    with patch.object(c.s, "venta_por_clave", return_value="v"), patch.object(c.s, "devolver") as devolver:
        c.devolucion("k", "datos", ADMIN)
    devolver.assert_called_once_with(db, ADMIN, "v", "datos")


# --- Reportes, respaldos y manejo de errores ---

def test_reportes_json(repo):
    repo["filas"].return_value = []
    assert c.reporte_inventario(u=ADMIN)["datos"] == []
    assert c.reporte_ventas(HOY, HOY, u=ADMIN)["datos"] == []
    assert c.frecuentes(HOY, HOY, "neto", ADMIN) == []
    repo["filas"].return_value = [{"id": 1, "totales": '{"esperado": 5}'}]
    assert c.reporte_cierres(u=ADMIN)["datos"][0]["totales"] == {"esperado": 5}


@pytest.mark.parametrize("funcion", [c.reporte_ventas, c.frecuentes])
def test_reportes_rechazan_rango_invertido(funcion):
    assert "Rango" in error(funcion, HOY, date(2026, 1, 1), u=ADMIN).detalle


def test_rendir_pdf():
    with patch.object(c, "pdf", return_value=b"%PDF") as generar:
        r = c.rendir("T", [{"a": 1, "b": 2}], "pdf", ["filtro"])
    assert r.media_type == "application/pdf"
    assert generar.call_args.args[1][1:] == ["filtro", "a: 1, b: 2"]


def test_respaldos():
    with patch.object(c.respaldos, "respaldar", return_value="r") as respaldar, \
         patch.object(c.respaldos, "eventos", return_value=[]):
        assert c.crear_respaldo({"nombre": "tec"}) == "r"
        assert c.consultar_respaldos(ADMIN) == []
    respaldar.assert_called_once_with("tec")


def ejecutar(corrutina):
    import asyncio
    return asyncio.run(corrutina)


def test_manejadores_de_error():
    r = ejecutar(c.error_operacion(None, s.ErrorOperacion("no", 404)))
    assert (r.status_code, r.body) == (404, b'{"detail":"no"}')
    assert ejecutar(c.error_integridad(None, None)).status_code == 409


def test_ciclo_inicia_la_base():
    async def arrancar():
        async with c.ciclo(c.app):
            pass
    with patch.object(c, "iniciar") as iniciar:
        ejecutar(arrancar())
    iniciar.assert_called_once_with()
