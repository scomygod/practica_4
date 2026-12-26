"""Repositorio, modelos de entrada y generación de PDF (estilo pytest)."""
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from app import documentos, modelos as m, repositorio as r


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(r, "DB", tmp_path / "datos" / "prueba.sqlite")
    r.iniciar()
    return r.DB


def test_iniciar_crea_el_archivo_y_las_claves_foraneas(base):
    db = r.conectar()
    assert base.is_file()
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    db.close()


def test_insertar_editar_y_consultar(base):
    with r.transaccion() as db:
        uid = r.insertar(db, "usuario", nombre="ana", clave="x", rol="admin")
        r.editar(db, "usuario", uid, nombre="eva")
    with r.transaccion() as db:
        assert r.uno(db, "SELECT nombre FROM usuario WHERE id=?", uid) == {"nombre": "eva"}
        assert r.filas(db, "SELECT nombre FROM usuario") == [{"nombre": "eva"}]
        assert r.uno(db, "SELECT * FROM usuario WHERE id=?", 999) is None


def test_transaccion_revierte_ante_error(base):
    with pytest.raises(RuntimeError):
        with r.transaccion() as db:
            r.insertar(db, "usuario", nombre="ana", clave="x", rol="admin")
            raise RuntimeError("fallo")
    with r.transaccion() as db:
        assert r.filas(db, "SELECT * FROM usuario") == []


@pytest.mark.parametrize("modelo,datos", [
    (m.Apertura, {"caja": "   ", "fondo": "1"}),
    (m.Apertura, {"caja": "C1", "fondo": "-0.01"}),
    (m.Apertura, {"caja": "C1", "fondo": "1.001"}),
    (m.VentaLinea, {"producto_id": 1, "cantidad": 0}),
    (m.VentaLinea, {"producto_id": 1, "cantidad": "2"}),
    (m.Movimiento, {"valor": "0", "concepto": "x"}),
    (m.Usuario, {"nombre": "a", "rol": "cajero", "clave": "corta"}),
    (m.Usuario, {"nombre": "a", "rol": "jefe"}),
    (m.Configuracion, {"local": "L", "serie": "S", "medios": []}),
])
def test_modelos_rechazan_entradas_invalidas(modelo, datos):
    with pytest.raises(ValidationError):
        modelo(**datos)


def test_texto_se_recorta():
    assert m.Motivo(motivo="  daño  ").motivo == "daño"


def test_pdf_real_con_codigo_de_barras():
    assert documentos.pdf("Etiqueta", ["USD 1.00"], "123456").startswith(b"%PDF")


def test_pdf_escapa_el_texto_y_omite_barras():
    with patch.object(documentos, "Paragraph") as parrafo, \
         patch.object(documentos, "SimpleDocTemplate", MagicMock()), \
         patch.object(documentos, "createBarcodeDrawing") as barras:
        documentos.pdf("A<B", ["x & y"])
    assert [c.args[0] for c in parrafo.call_args_list] == ["A&lt;B", "x &amp; y"]
    barras.assert_not_called()
