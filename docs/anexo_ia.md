# Anexo: uso de Inteligencia Artificial

## Herramienta utilizada

Claude (Anthropic), modelo Claude Sonnet 5.6. Se usó para generar **toda la suite** de pruebas, los doctest, la configuración de cobertura y el borrador de este anexo. El ejemplo siguiente se pidió en una consulta separada, sin acceso al resto del proyecto, y su respuesta se conserva sin cambios.

## Prompt utilizado

> Genera una prueba unitaria en Python con unittest y unittest.mock para la siguiente función del módulo app.servicios. Responde solo con el código y una explicación breve. No uses herramientas ni leas archivos.

```python
MEDIOS = ("efectivo","tarjeta","transferencia")

def arqueo(db,id):
    turno = registro(db,"turno",id)
    cobros = {m:0 for m in MEDIOS}
    reembolsos = dict(cobros)
    for r in filas(db,"SELECT medio,sum(aplicado) valor FROM pago JOIN venta ON venta.id=pago.venta_id WHERE turno_id=? AND estado='confirmada' GROUP BY medio",id):
        cobros[r["medio"]]=r["valor"]
    for r in filas(db,"SELECT medio,sum(total) valor FROM devolucion WHERE turno_id=? GROUP BY medio",id):
        reembolsos[r["medio"]]=r["valor"]
    mov = {r["tipo"]:r["valor"] for r in filas(db,"SELECT tipo,sum(valor) valor FROM movimiento WHERE turno_id=? GROUP BY tipo",id)}
    ingresos,retiros = mov.get("ingreso",0),mov.get("retiro",0)
    efectivo = turno["fondo"]+cobros["efectivo"]-reembolsos["efectivo"]+ingresos-retiros
    return {"caja":turno["caja"],"cajero_id":turno["usuario_id"],"fondo":turno["fondo"],
            "cobros":cobros,"reembolsos":reembolsos,"ingresos":ingresos,"retiros":retiros,"esperado":efectivo}
```

## Respuesta obtenida

```python
import unittest
from unittest.mock import ANY, call, patch, sentinel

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


if __name__ == "__main__":
    unittest.main()
```

**Explicación:**

- Se simulan `registro` y `filas` en `app.servicios`, por lo que no se necesita una base de datos. `side_effect` entrega en orden los resultados de cobros, reembolsos y movimientos.
- El primer caso comprueba que solo el efectivo, el fondo, los ingresos y los retiros afectan a `esperado`, y que tarjeta y transferencia no.
- El segundo comprueba los valores en cero cuando el turno no tiene operaciones.

Las pruebas no validan el SQL (por ejemplo, el filtro `estado='confirmada'`); para eso haría falta una prueba de integración con SQLite en memoria. No ejecuté el código.

## Revisión crítica

La prueba no es trivial: verifica el resultado completo, la fórmula del efectivo y el turno sin operaciones. Pero `ANY` ignora el SQL: al eliminar `estado='confirmada'`, seguía aprobando aunque se contaran ventas pendientes. Agregué `TestArqueoConsultas`, que ejecuta las consultas reales en SQLite en memoria con ventas pendientes y de otro turno. Con el mismo error, ahora falla.

La versión corregida está en `tests/unit/test_arqueo.py`.

## Cómo repetir la comprobación

1. En `app/servicios.py`, borra `AND estado='confirmada'` de la consulta de `arqueo`.
2. Ejecuta `python -m pytest tests/unit/test_arqueo.py`. `TestArqueo` pasa y `TestArqueoConsultas` falla.
3. Restaura la línea.
