import unittest
from unittest.mock import ANY, call, patch, sentinel

from app import repositorio as r
from app.servicios import arqueo


class TestArqueo(unittest.TestCase):
    def setUp(self):
        self.turno = {"caja": "Caja 1", "usuario_id": 3, "fondo": 100}

        patcher_registro = patch("app.servicios.registro", return_value=self.turno)
        patcher_filas = patch("app.servicios.filas")
        self.mock_registro = patcher_registro.start()
        self.mock_filas = patcher_filas.start()
        self.addCleanup(patch.stopall)

    def test_calcula_arqueo_con_cobros_reembolsos_y_movimientos(self):
        # Un resultado por consulta, en el orden en que se ejecutan
        self.mock_filas.side_effect = [
            [{"medio": "efectivo", "valor": 500}, {"medio": "tarjeta", "valor": 200}],
            [{"medio": "efectivo", "valor": 50}, {"medio": "transferencia", "valor": 30}],
            [{"tipo": "ingreso", "valor": 40}, {"tipo": "retiro", "valor": 70}],
        ]

        resultado = arqueo(sentinel.db, 7)

        self.assertEqual(resultado, {
            "caja": "Caja 1",
            "cajero_id": 3,
            "fondo": 100,
            "cobros": {"efectivo": 500, "tarjeta": 200, "transferencia": 0},
            "reembolsos": {"efectivo": 50, "tarjeta": 0, "transferencia": 30},
            "ingresos": 40,
            "retiros": 70,
            "esperado": 520,  # 100 + 500 - 50 + 40 - 70
        })
        self.mock_registro.assert_called_once_with(sentinel.db, "turno", 7)
        self.assertEqual(self.mock_filas.call_args_list, [call(sentinel.db, ANY, 7)] * 3)

    def test_turno_sin_operaciones_espera_solo_el_fondo(self):
        self.mock_filas.side_effect = [[], [], []]

        resultado = arqueo(sentinel.db, 7)

        ceros = {"efectivo": 0, "tarjeta": 0, "transferencia": 0}
        self.assertEqual(resultado["cobros"], ceros)
        self.assertEqual(resultado["reembolsos"], ceros)
        self.assertEqual(resultado["ingresos"], 0)
        self.assertEqual(resultado["retiros"], 0)
        self.assertEqual(resultado["esperado"], 100)


class TestArqueoConsultas(unittest.TestCase):
    """Corrección: ejecuta el SQL real sobre SQLite en memoria."""

    def test_solo_cuenta_ventas_confirmadas_del_turno(self):
        db = r.sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = r.sqlite3.Row
        db.executescript("""
            CREATE TABLE turno(id INTEGER, caja TEXT, usuario_id INTEGER, fondo INTEGER);
            CREATE TABLE venta(id INTEGER, turno_id INTEGER, estado TEXT);
            CREATE TABLE pago(venta_id INTEGER, medio TEXT, aplicado INTEGER);
            CREATE TABLE devolucion(turno_id INTEGER, medio TEXT, total INTEGER);
            CREATE TABLE movimiento(turno_id INTEGER, tipo TEXT, valor INTEGER);
            INSERT INTO turno VALUES (1,'C1',3,100);
            INSERT INTO venta VALUES (1,1,'confirmada'),(2,1,'pendiente'),(3,2,'confirmada');
            INSERT INTO pago VALUES (1,'efectivo',500),(2,'efectivo',900),(3,'efectivo',700);
        """)

        self.assertEqual(arqueo(db, 1)["esperado"], 600)


if __name__ == "__main__":
    unittest.main()
