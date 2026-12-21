import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB = Path(os.getenv("MINIMERCADO_DB", "datos/minimercado.sqlite"))

def conectar():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

@contextmanager
def transaccion():
    db = conectar()
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

def iniciar():
    with conectar() as db:
        db.executescript(Path(__file__).with_name("esquema.sql").read_text(encoding="utf-8"))

def filas(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]

def uno(db, sql, *args):
    r = db.execute(sql,args).fetchone()
    return dict(r) if r else None

def insertar(db, tabla, **datos):
    columnas = ",".join(datos)
    marcas = ",".join("?" for _ in datos)
    return db.execute(f"INSERT INTO {tabla} ({columnas}) VALUES ({marcas})", tuple(datos.values())).lastrowid

def editar(db, tabla, id, **datos):
    campos = ",".join(f"{k}=?" for k in datos)
    db.execute(f"UPDATE {tabla} SET {campos} WHERE id=?", (*datos.values(),id))
