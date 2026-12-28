"""Respaldos y comandos de operación sobre carpetas temporales."""
import sys
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

from app import operacion, repositorio as r, respaldos, servicios as s

CLAVE = "Clave segura 123"
AUSENTE = "0" * 24


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setattr(r, "DB", tmp_path / "base.sqlite")
    monkeypatch.setenv("MINIMERCADO_RESPALDOS", str(tmp_path / "copias"))
    monkeypatch.setenv("MINIMERCADO_CLAVE_RESPALDO", Fernet.generate_key().decode())
    r.iniciar()


def usuario(nombre="tec", rol="tecnico"):
    with r.transaccion() as db:
        return r.insertar(db, "usuario", nombre=nombre, clave=s.hash_clave(CLAVE), rol=rol)


def nombres():
    with r.transaccion() as db:
        return [x["nombre"] for x in r.filas(db, "SELECT nombre FROM usuario ORDER BY id")]


def test_respaldar_y_restaurar_recupera_datos_y_cierra_sesiones(entorno):
    uid = usuario()
    with r.transaccion() as db:
        r.insertar(db, "sesion", token="t", usuario_id=uid, actividad=1)
    copia = respaldos.respaldar("tec")
    usuario("extra")
    assert respaldos.restaurar("tec", copia["id"])["estado"] == "restaurado"
    assert nombres() == ["tec"]
    with r.transaccion() as db:
        assert r.filas(db, "SELECT * FROM sesion") == []
    assert [e["estado"] for e in respaldos.eventos()] == ["creado", "restaurado"]


def test_sin_eventos(entorno):
    assert respaldos.eventos() == []


def test_sin_clave_de_cifrado(entorno, monkeypatch):
    monkeypatch.delenv("MINIMERCADO_CLAVE_RESPALDO")
    with pytest.raises(s.ErrorOperacion) as error:
        respaldos.respaldar("tec")
    assert error.value.codigo == 503


@pytest.mark.parametrize("identificador,codigo", [("../base", 409), (AUSENTE, 404)])
def test_restaurar_rechaza_identificador(entorno, identificador, codigo):
    with pytest.raises(s.ErrorOperacion) as error:
        respaldos.restaurar("tec", identificador)
    assert error.value.codigo == codigo


def test_restaurar_rechaza_saldo_que_no_cuadra_con_kardex(entorno):
    with r.transaccion() as db:
        p = r.insertar(db, "producto", codigo="A", barras="1", nombre="A", categoria="C", unidad="u",
                       costo=0, precio=1, impuesto="0", minimo=0, activo=1, perecedero=0, ubicacion="x")
        r.insertar(db, "lote", producto_id=p, codigo="L", saldo=5)
    copia = respaldos.respaldar("tec")
    with pytest.raises(s.ErrorOperacion) as error:
        respaldos.restaurar("tec", copia["id"])
    assert "kardex" in error.value.detalle


def test_error_de_escritura_queda_en_la_bitacora(entorno):
    with patch.object(respaldos.r, "conectar", side_effect=OSError("disco")):
        with pytest.raises(s.ErrorOperacion) as error:
            respaldos.respaldar("tec")
    assert error.value.codigo == 500
    assert respaldos.eventos()[-1]["estado"] == "error"


def ejecutar(*args, claves=()):
    with patch.object(sys, "argv", ["operacion", *args]), \
         patch.object(operacion, "getpass", side_effect=list(claves)):
        operacion.main()


def test_crear_admin(entorno, capsys):
    ejecutar("crear-admin", "jefe", claves=[CLAVE, CLAVE])
    assert nombres() == ["jefe"]
    assert "creado" in capsys.readouterr().out


@pytest.mark.parametrize("claves,mensaje", [
    (["corta"], "10 caracteres"),
    ([CLAVE, CLAVE + "x"], "no coinciden"),
])
def test_crear_admin_rechaza_clave(entorno, capsys, claves, mensaje):
    with pytest.raises(SystemExit) as salida:
        ejecutar("crear-admin", "jefe", claves=claves)
    assert salida.value.code == 1
    assert mensaje in capsys.readouterr().err
    assert nombres() == []


def test_solo_se_crea_una_cuenta_inicial(entorno, capsys):
    usuario()
    with pytest.raises(SystemExit):
        ejecutar("crear-admin", "jefe", claves=[CLAVE, CLAVE])
    assert "Ya existe" in capsys.readouterr().err


def test_respaldar_restaurar_y_programado_desde_consola(entorno):
    usuario()
    ejecutar("respaldar", "tec", claves=[CLAVE])
    ejecutar("respaldo-programado")
    ident = respaldos.eventos()[0]["id"]
    ejecutar("restaurar", "tec", ident, "--servidor-detenido", claves=[CLAVE])
    assert [e["estado"] for e in respaldos.eventos()] == ["creado", "creado", "restaurado"]


def test_consola_exige_cuenta_tecnica(entorno, capsys):
    usuario("jefe", "admin")
    with pytest.raises(SystemExit):
        ejecutar("respaldar", "jefe", claves=[CLAVE])
    assert "técnico" in capsys.readouterr().err
    assert respaldos.eventos() == []
