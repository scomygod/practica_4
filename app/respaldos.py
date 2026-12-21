import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from cryptography.fernet import Fernet

from . import repositorio as r, servicios as s

def carpeta():
    raiz=Path(os.getenv("MINIMERCADO_RESPALDOS",str(r.DB.parent/"respaldos")))
    raiz.mkdir(parents=True,exist_ok=True,mode=0o700)
    return raiz

def cifrador():
    clave=os.getenv("MINIMERCADO_CLAVE_RESPALDO")
    s.exigir(clave,"El servidor no tiene clave de respaldo configurada",503)
    return Fernet(clave.encode())

def eventos():
    diario=carpeta()/"bitacora.jsonl"
    return [json.loads(x) for x in diario.read_text(encoding="utf-8").splitlines()] if diario.exists() else []

def anotar(usuario,id,estado,archivo):
    dato={"id":id,"estado":estado,"fecha":s.ahora(),"usuario":usuario,"ubicacion":archivo.name}
    with (carpeta()/"bitacora.jsonl").open("a",encoding="utf-8") as f:
        f.write(json.dumps(dato)+"\n")
    return dato

def respaldar(usuario):
    cifrado=cifrador()
    id=secrets.token_hex(12)
    archivo=carpeta()/f"{id}.fernet"
    try:
        with closing(r.conectar()) as origen, closing(sqlite3.connect(":memory:")) as copia:
            origen.backup(copia)
            copia.execute("DELETE FROM sesion")
            copia.commit()
            datos=cifrado.encrypt(copia.serialize())
        with archivo.open("xb") as f:
            f.write(datos)
    except (OSError,sqlite3.Error):
        anotar(usuario,id,"error",archivo)
        raise s.ErrorOperacion("Error al generar el respaldo",500)
    return anotar(usuario,id,"creado",archivo)

def restaurar(usuario,id):
    s.exigir(re.fullmatch(r"[0-9a-f]{24}",id),"Identificador de respaldo inválido")
    archivo=carpeta()/f"{id}.fernet"
    s.exigir(archivo.is_file(),"Respaldo no encontrado",404)
    datos=cifrador().decrypt(archivo.read_bytes())
    with closing(sqlite3.connect(":memory:")) as copia:
        copia.deserialize(datos)
        s.exigir(copia.execute("PRAGMA integrity_check").fetchone()[0]=="ok","Respaldo inválido")
        s.exigir(not copia.execute("PRAGMA foreign_key_check").fetchone(),"El respaldo contiene referencias inválidas")
        saldo=copia.execute("""SELECT l.id FROM lote l LEFT JOIN kardex k ON l.id=k.lote_id
            GROUP BY l.id HAVING l.saldo<>COALESCE(SUM(k.cantidad),0)""").fetchone()
        s.exigir(not saldo,"Los saldos del respaldo no coinciden con el kardex")
        with closing(r.conectar()) as destino:
            copia.backup(destino)
    return anotar(usuario,id,"restaurado",archivo)
