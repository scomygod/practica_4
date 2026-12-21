"""Pruebas de integración con una base temporal. Ejecutar como módulo."""
import concurrent.futures
from datetime import date,timedelta
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import repositorio as r, servicios as s, respaldos
from app.controladores import app

def ejecutar(raiz):
    r.DB=Path(raiz)/"pruebas.sqlite"
    os.environ["MINIMERCADO_CLAVE_RESPALDO"]=Fernet.generate_key().decode()
    clave="Clave para pruebas 123"
    with TestClient(app) as cliente:
        def llamar(metodo,ruta,datos=None,token=None,codigo=200):
            resultado=cliente.request(metodo,ruta,json=datos,headers={"Authorization":"Bearer "+token} if token else {})
            assert resultado.status_code==codigo,(metodo,ruta,resultado.status_code,resultado.text)
            return resultado.content if resultado.headers.get("content-type")=="application/pdf" else resultado.json()

        with r.transaccion() as db:
            r.insertar(db,"usuario",nombre="admin",clave=s.hash_clave(clave),rol="admin")
        def login(nombre):
            return llamar("POST","/sesiones",{"nombre":nombre,"clave":clave})["access_token"]
        admin=login("admin")
        def cuenta(nombre,rol):
            return llamar("POST","/usuarios",{"nombre":nombre,"rol":rol,"clave":clave},admin,201)["id"]
        cuenta("caja","cajero")
        cuenta("caja2","cajero")
        cuenta("bodega","bodega")
        cuenta("compras","compras")
        cuenta("tecnico","tecnico")
        cuenta("bloqueo","cajero")
        cuenta("inactivo","cajero")
        caja,caja2,bodega,compras,tecnico=map(login,["caja","caja2","bodega","compras","tecnico"])
        llamar("GET","/usuarios",token=caja,codigo=403)
        llamar("GET","/productos",token=tecnico,codigo=403)
        caducado=login("inactivo")
        for i in range(5):
            llamar("POST","/sesiones",{"nombre":"bloqueo","clave":"incorrecta"},codigo=401 if i<4 else 423)
        llamar("POST","/sesiones",{"nombre":"bloqueo","clave":clave},codigo=423)
        with r.transaccion() as db:
            db.execute("UPDATE sesion SET actividad=? WHERE usuario_id=(SELECT id FROM usuario WHERE nombre='inactivo')",(int(time.time())-901,))
        llamar("GET","/productos",token=caducado,codigo=401)
        config={"local":"Minimercado de prueba","serie":"INT","medios":["efectivo","tarjeta","transferencia"],"tasas":[0,15]}
        llamar("PUT","/configuracion",config,admin)
        producto={"codigo":"LEC-1","barras":"1234567","nombre":"Leche","categoria":"Lácteos","precio":"2.30","impuesto":"15","minimo":1,"perecedero":True}
        pid=llamar("POST","/productos",producto,admin,201)["id"]
        llamar("POST","/productos",producto,admin,409)
        print("P-01 | bloqueo, permisos, catálogo único y configuración")

        proveedor=llamar("POST","/proveedores",{"identificacion":"P01","nombre":"Proveedor de prueba"},compras,201)["id"]
        hoy=date.fromisoformat(s.ahora()[:10])
        orden=llamar("POST","/pedidos",{"numero":"PC-1","proveedor_id":proveedor,"fecha":str(hoy),"lineas":[{"producto_id":pid,"cantidad":4,"costo":"1.00"}]},compras,201)
        oid=orden["id"]
        llamar("POST",f"/pedidos/{oid}/enviar",token=compras)
        linea=orden["lineas"][0]["id"]
        def recibir(documento,cantidad,lote,vence,codigo=201):
            return llamar("POST",f"/recepciones/{oid}",{"documento":documento,"fecha":str(hoy),"lineas":[{"pedido_linea_id":linea,"cantidad":cantidad,"lote":lote,"vence":vence}]},bodega,codigo)
        proximo=str(hoy+timedelta(days=3))
        assert recibir("R01",2,"L1",proximo)["pedido"]["estado"]=="parcial"
        recibir("R01",1,"L1",proximo,409)
        recibir("R02",3,"L1",proximo,409)
        recibir("R02",1,None,None,409)
        recibir("R02",1,"V",str(hoy-timedelta(days=1)))
        assert recibir("R03",1,"L2",str(hoy+timedelta(days=7)))["pedido"]["estado"]=="recibido"
        print("P-02 | recepción parcial, duplicados, exceso y vencimiento obligatorio")

        lotes=llamar("GET",f"/productos/{pid}/lotes",token=bodega)
        lid=next(x["id"] for x in lotes if x["codigo"]=="L1")
        ajuste=llamar("POST","/ajustes",{"lote_id":lid,"diferencia":-1,"motivo":"Daño","evidencia":"Unidad rota"},bodega,201)["id"]
        llamar("POST",f"/ajustes/{ajuste}/aprobar",token=bodega,codigo=403)
        llamar("POST",f"/ajustes/{ajuste}/aprobar",token=admin)
        assert llamar("GET","/productos?busqueda=1234567",token=caja)[0]["stock"]==2
        assert llamar("GET",f"/productos/{pid}/etiqueta",token=caja).startswith(b"%PDF")
        assert llamar("GET","/reportes/inventario?formato=pdf",token=bodega).startswith(b"%PDF")
        print("P-03 | ajuste autorizado, búsqueda por barras, etiqueta e inventario PDF")

        t1=llamar("POST","/turnos",{"caja":"C1","fondo":"10"},caja,201)["id"]
        llamar("POST","/turnos",{"caja":"C1","fondo":"0"},caja2,409)
        t2=llamar("POST","/turnos",{"caja":"C2","fondo":"10"},caja2,201)["id"]
        cid=llamar("POST","/clientes",{"identificacion":"CLIENTE1","nombres":"Cliente prueba"},caja,201)["id"]
        def borrador(clave,turno,token,cliente_id=None):
            llamar("PUT","/ventas/"+clave,{"turno_id":turno,"cliente_id":cliente_id,"lineas":[{"producto_id":pid,"cantidad":1}]},token)
        borrador("principal",t1,caja,cid)
        assert llamar("GET","/ventas/principal/total",token=caja)["total"]==230
        llamar("PUT",f"/productos/{pid}",{**producto,"precio":"2.50"},admin)
        confirmacion={"total":"2.50","pagos":[{"medio":"efectivo","aplicado":"1.50","entregado":"2.00"},{"medio":"tarjeta","aplicado":"1.00","referencia":"REC-1"}]}
        llamar("POST","/ventas/principal/confirmacion",{**confirmacion,"total":"2.30"},caja,409)
        assert llamar("GET","/ventas/principal",token=caja)["estado"]=="pendiente"
        venta=llamar("POST","/ventas/principal/confirmacion",confirmacion,caja)
        assert venta["total"]==250 and venta["cambio"]==50
        assert llamar("POST","/ventas/principal/confirmacion",confirmacion,caja)==venta
        assert llamar("GET","/ventas/principal/comprobante",token=caja).startswith(b"%PDF")
        assert next(x for x in llamar("GET",f"/productos/{pid}/lotes",token=bodega) if x["codigo"]=="L1")["saldo"]==0

        borrador("disputa-a",t1,caja)
        borrador("disputa-b",t2,caja2)
        cobro={"total":"2.50","pagos":[{"medio":"efectivo","aplicado":"2.50","entregado":"2.50"}]}
        def intentar(x):
            token,clave=x
            return cliente.post(f"/ventas/{clave}/confirmacion",json=cobro,headers={"Authorization":"Bearer "+token}).status_code
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(intentar,[(caja,"disputa-a"),(caja2,"disputa-b")]))==[200,409]
        assert llamar("GET","/productos",token=caja)[0]["stock"]==0
        print("P-04 | nuevo total, pago mixto, cambio, idempotencia, FEFO y última unidad concurrente")

        dev={"turno_id":t1,"medio":"efectivo","motivo":"Devolución de prueba","lineas":[{"venta_linea_id":venta["lineas"][0]["id"],"cantidad":1,"apta":True}]}
        llamar("POST","/ventas/principal/devoluciones",dev,caja,403)
        assert llamar("POST","/ventas/principal/devoluciones",dev,admin,201)["total"]==250
        llamar("POST","/ventas/principal/devoluciones",dev,admin,409)
        assert llamar("GET","/productos",token=caja)[0]["stock"]==1
        print("P-05 | devolución autorizada, límite y recuperación del lote")

        llamar("POST",f"/turnos/{t1}/movimientos/ingreso",{"valor":"1.00","concepto":"Fondo adicional"},caja,201)
        llamar("POST",f"/turnos/{t1}/movimientos/retiro",{"valor":"100","concepto":"Retiro"},admin,409)
        ar=llamar("GET",f"/turnos/{t1}/arqueo",token=caja)
        assert ar["esperado"]==1000+ar["cobros"]["efectivo"]+100-250
        cierre=llamar("POST",f"/turnos/{t1}/cierre",{"contado":str(ar["esperado"]/100)},caja,201)
        assert cierre["diferencia"]==0
        llamar("POST",f"/turnos/{t1}/movimientos/ingreso",{"valor":"1","concepto":"Cerrado"},caja,409)
        llamar("POST",f"/turnos/{t1}/reapertura",{"motivo":"Prueba"},admin)
        assert llamar("GET",f"/reportes/cierres?turno_id={t1}&formato=pdf",token=admin).startswith(b"%PDF")
        print("P-06 | arqueo, saldo, cierre, reapertura y PDF")

        rango=f"desde={hoy}&hasta={hoy}"
        informe=llamar("GET","/reportes/ventas?"+rango,token=admin)["datos"][0]
        assert informe["ventas_centavos"]==500 and informe["devoluciones_centavos"]==250 and informe["neto_centavos"]==250
        assert llamar("GET","/reportes/clientes?"+rango,token=admin)[0]["neto"]==0
        assert llamar("GET",f"/clientes/{cid}/historial",token=caja)["ventas"]
        llamar("GET","/reportes/ventas?"+rango,token=bodega,codigo=403)
        print("P-07 | historial de cliente, neto, devoluciones y permisos")

        spec=llamar("GET","/openapi.json")
        assert "/ventas/{clave}/confirmacion" in spec["paths"]
        assert cliente.get("/docs").status_code==200
        copia=llamar("POST","/respaldos",token=tecnico,codigo=201)
        llamar("POST","/respaldos",token=admin,codigo=403)
    respaldos.restaurar("tecnico",copia["id"])
    with r.transaccion() as db:
        assert r.uno(db,"SELECT COUNT(*) n FROM venta WHERE estado='confirmada'")["n"]==2
        assert r.uno(db,"SELECT COUNT(*) n FROM sesion")["n"]==0
    assert respaldos.eventos()[-1]["estado"]=="restaurado"
    print(f"P-08 | {len(spec['paths'])} rutas OpenAPI, respaldo cifrado y restauración de prueba")

if __name__=="__main__":
    with TemporaryDirectory() as carpeta:
        ejecutar(carpeta)
