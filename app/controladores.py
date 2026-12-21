from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
import hashlib
import json
import secrets
import sqlite3
import time
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import modelos as m, servicios as s
from .documentos import pdf
from .repositorio import editar, filas, iniciar, insertar, transaccion, uno

@asynccontextmanager
async def ciclo(app):
    iniciar()
    yield

app = FastAPI(title="Minimercado Grupo 09", version="1.0.0",lifespan=ciclo,
              description="Backend T02.03. Solicitudes monetarias en USD decimal. Respuestas monetarias en centavos enteros. Horario America/Guayaquil.")

@app.exception_handler(s.ErrorOperacion)
async def error_operacion(request, exc):
    return JSONResponse(status_code=exc.codigo,content={"detail":exc.detalle})

@app.exception_handler(sqlite3.IntegrityError)
async def error_integridad(request, exc):
    return JSONResponse(status_code=409,content={"detail":"Registro duplicado o restricción de integridad incumplida"})

seguridad = HTTPBearer(auto_error=False)

def sesion(*roles):
    def autenticar(cred: Annotated[HTTPAuthorizationCredentials | None,Depends(seguridad)]):
        s.exigir(cred,"Se requiere una sesión",401)
        token = hashlib.sha256(cred.credentials.encode()).hexdigest()
        t = int(time.time())
        with transaccion() as db:
            u = uno(db,"SELECT u.id,u.nombre,u.rol FROM sesion s JOIN usuario u ON u.id=s.usuario_id WHERE token=? AND actividad>? AND activo=1",token,t-900)
            s.exigir(u,"Sesión vencida o inválida",401)
            s.exigir(u["rol"] in roles,"Permiso insuficiente",403)
            db.execute("UPDATE sesion SET actividad=? WHERE token=?",(t,token))
        return u
    return Depends(autenticar)

admin = sesion("admin")
compras = sesion("admin","compras")
bodega = sesion("admin","bodega")
consulta_compras = sesion("admin","compras","bodega")
caja = sesion("admin","cajero")
comercial = sesion("admin","compras","bodega","cajero")
tecnico = sesion("tecnico")

def descargar(titulo,lineas,nombre,barras=None):
    return Response(pdf(titulo,lineas,barras),media_type="application/pdf",
                    headers={"Content-Disposition":f'inline; filename="{nombre}.pdf"'})

@app.post("/sesiones",tags=["Configuración"])
def acceder(data:m.Acceso):
    """Inicia sesión con una cuenta activa. Use el token en Authorize."""
    t = int(time.time())
    with transaccion() as db:
        u = uno(db,"SELECT * FROM usuario WHERE nombre=?",data.nombre)
        s.exigir(u and u["activo"],"Credenciales inválidas",401)
        s.exigir(u["bloqueo"]<=t,"Cuenta bloqueada temporalmente",423)
        if s.validar_clave(data.clave,u["clave"]):
            editar(db,"usuario",u["id"],fallos=0,bloqueo=0)
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM sesion WHERE actividad<=?",(t-900,))
            insertar(db,"sesion",token=hashlib.sha256(token.encode()).hexdigest(),usuario_id=u["id"],actividad=t)
            return {"access_token":token,"token_type":"bearer","rol":u["rol"]}
        n = u["fallos"]+1 if not u["bloqueo"] else 1
        editar(db,"usuario",u["id"],fallos=n,bloqueo=t+900 if n>=5 else 0)
    raise s.ErrorOperacion("Credenciales inválidas" if n<5 else "Cuenta bloqueada por 15 minutos",401 if n<5 else 423)

@app.get("/usuarios",tags=["Configuración"])
def usuarios(u=admin):
    with transaccion() as db:
        return filas(db,"SELECT id,nombre,rol,activo FROM usuario ORDER BY id")

def guardar_usuario(db,u,data,id=None):
    d = data.model_dump(exclude={"clave"})
    if data.clave:
        d["clave"] = s.hash_clave(data.clave)
    if id is None:
        s.exigir(data.clave,"Indique una contraseña inicial")
        id = insertar(db,"usuario",**d)
    else:
        s.registro(db,"usuario",id)
        s.exigir(id!=u["id"] or (data.activo and data.rol=="admin"),"Conserve activa su cuenta administrativa")
        editar(db,"usuario",id,**d)
        db.execute("DELETE FROM sesion WHERE usuario_id=?",(id,))
    s.auditar(db,u,"usuario_permisos",id)
    return {"id":id}

@app.post("/usuarios",tags=["Configuración"],status_code=201)
def crear_usuario(data:m.Usuario,u=admin):
    with transaccion() as db:
        return guardar_usuario(db,u,data)

@app.put("/usuarios/{id}",tags=["Configuración"])
def modificar_usuario(id:int,data:m.Usuario,u=admin):
    with transaccion() as db:
        return guardar_usuario(db,u,data,id)

@app.get("/configuracion",tags=["Configuración"])
def configuracion(u=comercial):
    with transaccion() as db:
        r=s.registro(db,"configuracion",1)
        return {**r,"medios":json.loads(r["medios"]),"tasas":json.loads(r["tasas"])}

@app.put("/configuracion",tags=["Configuración"])
def actualizar_configuracion(data:m.Configuracion,u=admin):
    with transaccion() as db:
        editar(db,"configuracion",1,local=data.local,serie=data.serie,medios=json.dumps(data.medios),tasas=json.dumps([str(x) for x in data.tasas]))
        s.auditar(db,u,"configuracion",1)
    return {"id":1}

def guardar_producto(db,u,data,id=None):
    d = data.model_dump()
    d.update(precio=s.centavos(data.precio),costo=s.centavos(data.costo),impuesto=str(data.impuesto))
    tasas=json.loads(s.registro(db,"configuracion",1)["tasas"])
    s.exigir(data.impuesto in [Decimal(str(x)) for x in tasas],"Configure primero la tasa de impuesto")
    if id is None:
        id=insertar(db,"producto",**d)
    else:
        anterior=s.registro(db,"producto",id)
        s.exigir(anterior["perecedero"]==data.perecedero or not uno(db,"SELECT id FROM lote WHERE producto_id=? AND saldo>0",id),"Agote o ajuste el saldo antes de cambiar el control por lote")
        editar(db,"producto",id,**d)
    s.auditar(db,u,"producto_precio",id)
    return {"id":id}

@app.post("/productos",tags=["Catálogo"],status_code=201)
def crear_producto(data:m.Producto,u=admin):
    with transaccion() as db:
        return guardar_producto(db,u,data)

@app.put("/productos/{id}",tags=["Catálogo"])
def actualizar_producto(id:int,data:m.Producto,u=admin):
    with transaccion() as db:
        return guardar_producto(db,u,data,id)

def inventario(db,busqueda="",categoria="",ubicacion="",activos=False):
    q=f"%{busqueda}%"
    return filas(db,"""SELECT p.*,COALESCE(SUM(CASE WHEN l.vence IS NULL OR l.vence>=? THEN l.saldo ELSE 0 END),0) stock,
           MIN(CASE WHEN l.saldo>0 THEN l.vence END) proximo_vencimiento
           FROM producto p LEFT JOIN lote l ON l.producto_id=p.id
           WHERE (p.codigo LIKE ? OR p.barras LIKE ? OR p.nombre LIKE ?) AND p.categoria LIKE ?
           AND p.ubicacion LIKE ? AND (?=0 OR p.activo=1) GROUP BY p.id ORDER BY p.nombre""",
           s.ahora()[:10],q,q,q,f"%{categoria}%",f"%{ubicacion}%",activos)

def vista_producto(r,u):
    r["bajo_minimo"]=r["stock"]<=r["minimo"]
    if u["rol"]=="cajero":
        r.pop("costo")
    return r

@app.get("/productos",tags=["Catálogo"])
def productos(busqueda:str="",categoria:str="",u=comercial):
    with transaccion() as db:
        return [vista_producto(x,u) for x in inventario(db,busqueda,categoria,activos=u["rol"]=="cajero")]

@app.get("/productos/{id}/etiqueta",tags=["Catálogo"],responses={200:{"content":{"application/pdf":{}}}})
def etiqueta(id:int,u=comercial):
    with transaccion() as db:
        r=s.registro(db,"producto",id)
    return descargar(r["nombre"],[f"USD {r['precio']/100:.2f}",r["codigo"]],"etiqueta",r["barras"])

@app.post("/productos/{id}/promociones",tags=["Catálogo"],status_code=201)
def promocion(id:int,data:m.Promocion,u=admin):
    s.exigir(id==data.producto_id,"El producto debe coincidir con la ruta")
    s.exigir(data.inicio.utcoffset() is not None and data.fin.utcoffset() is not None and data.fin>data.inicio,"Intervalo inválido o sin zona horaria")
    inicio,fin=(x.astimezone(s.ZONA).isoformat(timespec="seconds") for x in (data.inicio,data.fin))
    with transaccion() as db:
        s.registro(db,"producto",id)
        s.exigir(not uno(db,"SELECT id FROM promocion WHERE producto_id=? AND inicio<? AND fin>?",id,fin,inicio),"Hay una promoción superpuesta")
        nuevo=insertar(db,"promocion",producto_id=id,porcentaje=str(data.porcentaje),inicio=inicio,fin=fin)
        s.auditar(db,u,"promocion",nuevo)
        return {"id":nuevo}

@app.post("/proveedores",tags=["Compras"],status_code=201)
def crear_proveedor(data:m.Proveedor,u=compras):
    with transaccion() as db:
        return {"id":insertar(db,"proveedor",**data.model_dump())}

@app.put("/proveedores/{id}",tags=["Compras"])
def modificar_proveedor(id:int,data:m.Proveedor,u=compras):
    with transaccion() as db:
        s.registro(db,"proveedor",id)
        editar(db,"proveedor",id,**data.model_dump())
        return {"id":id}

@app.get("/proveedores",tags=["Compras"])
def proveedores(busqueda:str="",u=compras):
    q=f"%{busqueda}%"
    with transaccion() as db:
        return filas(db,"SELECT * FROM proveedor WHERE identificacion LIKE ? OR nombre LIKE ?",q,q)

@app.post("/pedidos",tags=["Compras"],status_code=201)
def crear_pedido(data:m.Pedido,u=compras):
    with transaccion() as db:
        s.exigir(s.registro(db,"proveedor",data.proveedor_id)["activo"],"Proveedor inactivo")
        id=insertar(db,"pedido",numero=data.numero,proveedor_id=data.proveedor_id,fecha=data.fecha.isoformat(),estado="borrador")
        for x in data.lineas:
            s.exigir(s.registro(db,"producto",x.producto_id)["activo"],"Producto inactivo")
            insertar(db,"pedido_linea",pedido_id=id,producto_id=x.producto_id,cantidad=x.cantidad,costo=s.centavos(x.costo))
        return s.pedido_detalle(db,id)

@app.post("/pedidos/{id}/{accion}",tags=["Compras"])
def cambiar_pedido(id:int,accion:Literal["enviar","cancelar"],u=compras):
    with transaccion() as db:
        p=s.registro(db,"pedido",id)
        permitidos=("borrador",) if accion=="enviar" else ("borrador","enviado")
        s.exigir(p["estado"] in permitidos,"Transición de pedido no permitida")
        editar(db,"pedido",id,estado="enviado" if accion=="enviar" else "cancelado")
        s.auditar(db,u,"pedido_"+accion,id)
        return s.pedido_detalle(db,id)

@app.get("/pedidos/{id}",tags=["Compras"])
def pedido(id:int,u=consulta_compras):
    with transaccion() as db:
        return s.pedido_detalle(db,id)

@app.get("/pedidos",tags=["Compras"])
def pedidos(proveedor_id:int|None=None,desde:date=date.min,hasta:date=date.max,estado:str="",u=consulta_compras):
    with transaccion() as db:
        return [s.pedido_detalle(db,r["id"]) for r in filas(db,"SELECT id FROM pedido WHERE (? IS NULL OR proveedor_id=?) AND fecha BETWEEN ? AND ? AND estado LIKE ?",proveedor_id,proveedor_id,desde.isoformat(),hasta.isoformat(),f"%{estado}%")]

@app.post("/recepciones/{pedido_id}",tags=["Inventario"],status_code=201)
def recepcion(pedido_id:int,data:m.Recepcion,u=bodega):
    with transaccion() as db:
        return s.recibir(db,u,pedido_id,data)

@app.get("/recepciones",tags=["Compras"])
def recepciones(proveedor_id:int|None=None,desde:date=date.min,hasta:date=date.max,u=consulta_compras):
    with transaccion() as db:
        resultados=filas(db,"SELECT * FROM recepcion WHERE (? IS NULL OR proveedor_id=?) AND fecha BETWEEN ? AND ?",proveedor_id,proveedor_id,desde.isoformat(),hasta.isoformat())
        for r in resultados:
            r["lineas"]=filas(db,"SELECT r.*,p.producto_id,p.costo FROM recepcion_linea r JOIN pedido_linea p ON p.id=r.pedido_linea_id WHERE recepcion_id=?",r["id"])
        return resultados

@app.patch("/productos/{id}/ubicacion",tags=["Inventario"])
def ubicacion(id:int,ubicacion:m.Texto,u=bodega):
    with transaccion() as db:
        s.registro(db,"producto",id)
        editar(db,"producto",id,ubicacion=ubicacion)
        s.auditar(db,u,"ubicacion_producto",id)
        return {"id":id}

@app.get("/productos/{id}/kardex",tags=["Inventario"])
def kardex(id:int,u=bodega):
    with transaccion() as db:
        s.registro(db,"producto",id)
        return filas(db,"SELECT k.*,l.codigo,l.vence FROM kardex k JOIN lote l ON l.id=k.lote_id WHERE l.producto_id=? ORDER BY k.id",id)

@app.get("/productos/{id}/lotes",tags=["Inventario"])
def lotes(id:int,u=bodega):
    with transaccion() as db:
        return filas(db,"SELECT * FROM lote WHERE producto_id=? ORDER BY vence,id",id)

@app.post("/ajustes",tags=["Inventario"],status_code=201)
def solicitar_ajuste(data:m.Ajuste,u=bodega):
    s.exigir(data.diferencia!=0,"El ajuste debe modificar el saldo")
    with transaccion() as db:
        s.registro(db,"lote",data.lote_id)
        return {"id":insertar(db,"ajuste",solicita_id=u["id"],**data.model_dump())}

@app.get("/ajustes",tags=["Inventario"])
def ajustes(u=bodega):
    with transaccion() as db:
        return filas(db,"SELECT * FROM ajuste ORDER BY id DESC")

@app.post("/ajustes/{id}/aprobar",tags=["Inventario"])
def aprobar_ajuste(id:int,u=admin):
    with transaccion() as db:
        a=s.registro(db,"ajuste",id)
        s.exigir(a["aprueba_id"] is None,"Ajuste ya aprobado")
        s.mover_stock(db,u,a["lote_id"],a["diferencia"],ajuste_id=id)
        editar(db,"ajuste",id,aprueba_id=u["id"])
        s.auditar(db,u,"ajuste_aprobado",id,a["motivo"])
        return s.registro(db,"ajuste",id)

@app.post("/clientes",tags=["Clientes"],status_code=201)
def crear_cliente(data:m.Cliente,u=caja):
    with transaccion() as db:
        return {"id":insertar(db,"cliente",**data.model_dump())}

@app.get("/clientes",tags=["Clientes"])
def clientes(busqueda:str="",u=caja):
    q=f"%{busqueda}%"
    with transaccion() as db:
        return filas(db,"SELECT * FROM cliente WHERE identificacion LIKE ? OR nombres LIKE ?",q,q)

@app.get("/clientes/{id}/historial",tags=["Clientes"])
def historial(id:int,u=caja):
    filtro="" if u["rol"]=="admin" else " AND v.cajero_id=?"
    args=() if not filtro else (u["id"],)
    with transaccion() as db:
        return {"cliente":s.registro(db,"cliente",id),"ventas":filas(db,"SELECT v.id,v.serie,v.fecha,v.total,l.nombre,l.cantidad FROM venta v JOIN venta_linea l ON l.venta_id=v.id WHERE v.cliente_id=? AND v.estado='confirmada'"+filtro,id,*args)}

@app.post("/turnos",tags=["Caja"],status_code=201)
def abrir_turno(data:m.Apertura,u=caja):
    with transaccion() as db:
        id=insertar(db,"turno",caja=data.caja,usuario_id=u["id"],fecha=s.ahora(),fondo=s.centavos(data.fondo),estado="abierto")
        s.auditar(db,u,"turno_abierto",id)
        return s.registro(db,"turno",id)

@app.get("/turnos",tags=["Caja"])
def turnos(u=caja):
    with transaccion() as db:
        return filas(db,"SELECT * FROM turno WHERE (?='admin' OR usuario_id=?) ORDER BY id DESC",u["rol"],u["id"])

@app.post("/turnos/{id}/movimientos/{tipo}",tags=["Caja"],status_code=201)
def movimiento(id:int,tipo:Literal["ingreso","retiro"],data:m.Movimiento,u=caja):
    with transaccion() as db:
        s.turno_abierto(db,u,id)
        valor=s.centavos(data.valor)
        if tipo=="retiro":
            s.exigir(u["rol"]=="admin","Solo el administrador autoriza un retiro",403)
            s.exigir(valor<=s.arqueo(db,id)["esperado"],"Efectivo insuficiente")
        mid=insertar(db,"movimiento",turno_id=id,usuario_id=u["id"],autoriza_id=u["id"] if tipo=="retiro" else None,
                      tipo=tipo,valor=valor,concepto=data.concepto,fecha=s.ahora())
        s.auditar(db,u,"caja_"+tipo,mid)
        return {"id":mid}

@app.get("/turnos/{id}/arqueo",tags=["Caja"])
def arqueo(id:int,u=caja):
    with transaccion() as db:
        s.turno_abierto(db,u,id)
        return s.arqueo(db,id)

@app.post("/turnos/{id}/cierre",tags=["Caja"],status_code=201)
def cerrar(id:int,data:m.Cierre,u=caja):
    with transaccion() as db:
        s.turno_abierto(db,u,id)
        totales=s.arqueo(db,id)
        contado=s.centavos(data.contado)
        cid=insertar(db,"cierre",turno_id=id,fecha=s.ahora(),contado=contado,esperado=totales["esperado"],
                     diferencia=contado-totales["esperado"],totales=json.dumps(totales))
        editar(db,"turno",id,estado="cerrado")
        s.auditar(db,u,"turno_cerrado",cid)
        return {**s.registro(db,"cierre",cid),"totales":totales}

@app.post("/turnos/{id}/reapertura",tags=["Caja"])
def reabrir(id:int,data:m.Motivo,u=admin):
    with transaccion() as db:
        turno=s.registro(db,"turno",id)
        s.exigir(turno["estado"]=="cerrado","El turno ya está abierto")
        editar(db,"turno",id,estado="abierto")
        s.auditar(db,u,"turno_reabierto",id,data.motivo)
        return s.registro(db,"turno",id)

@app.put("/ventas/{clave}",tags=["Ventas"])
def guardar_borrador(clave:m.Texto,data:m.Borrador,u=caja):
    with transaccion() as db:
        s.turno_abierto(db,u,data.turno_id)
        if data.cliente_id is not None:
            s.registro(db,"cliente",data.cliente_id)
        for linea in data.lineas:
            s.registro(db,"producto",linea.producto_id)
        existe=uno(db,"SELECT id FROM venta WHERE clave=?",clave)
        if existe:
            v = s.venta_por_clave(db,u,clave)
            s.compra_pendiente(v)
            s.exigir(v["turno_id"]==data.turno_id,"El borrador pertenece a otro turno")
            editar(db,"venta",v["id"],borrador=data.model_dump_json(),cliente_id=data.cliente_id)
        else:
            insertar(db,"venta",clave=clave,turno_id=data.turno_id,cajero_id=u["id"],cliente_id=data.cliente_id,
                     estado="pendiente",borrador=data.model_dump_json(),fecha=s.ahora())
        return {"clave":clave,"estado":"pendiente"}

@app.get("/ventas/{clave}",tags=["Ventas"])
def estado_venta(clave:m.Texto,u=caja):
    with transaccion() as db:
        v=s.venta_por_clave(db,u,clave)
        if v["estado"]=="confirmada":
            return s.comprobante(db,v)
        return {"clave":clave,"estado":v["estado"],"borrador":json.loads(v["borrador"])}

@app.get("/ventas/{clave}/total",tags=["Ventas"])
def total_venta(clave:m.Texto,u=caja):
    with transaccion() as db:
        v=s.venta_por_clave(db,u,clave)
        s.turno_abierto(db,u,v["turno_id"])
        return s.cotizar(db,v)

@app.post("/ventas/{clave}/descuento",tags=["Ventas"])
def descuento(clave:m.Texto,data:m.Descuento,u=admin):
    with transaccion() as db:
        v=s.venta_por_clave(db,u,clave)
        s.turno_abierto(db,u,v["turno_id"])
        d=s.compra_pendiente(v)
        s.exigir(any(x["producto_id"]==data.producto_id for x in d["lineas"]),"El producto no está en la venta")
        d.setdefault("descuentos",{})[str(data.producto_id)]=str(data.porcentaje)
        editar(db,"venta",v["id"],borrador=json.dumps(d))
        s.auditar(db,u,"descuento_manual",v["id"])
        return s.cotizar(db,s.registro(db,"venta",v["id"]))

@app.post("/ventas/{clave}/confirmacion",tags=["Ventas"])
def confirmacion(clave:m.Texto,data:m.Confirmacion,u=caja):
    with transaccion() as db:
        return s.confirmar(db,u,clave,data)

@app.post("/ventas/{clave}/descarte",tags=["Ventas"])
def descartar(clave:m.Texto,u=caja):
    with transaccion() as db:
        v=s.venta_por_clave(db,u,clave)
        s.compra_pendiente(v)
        editar(db,"venta",v["id"],estado="descartada")
        s.auditar(db,u,"venta_descartada",v["id"])
        return {"estado":"descartada"}

@app.get("/ventas",tags=["Ventas"])
def ventas(numero:int|None=None,cajero_id:int|None=None,cliente_id:int|None=None,desde:date=date.min,hasta:date=date.max,u=caja):
    with transaccion() as db:
        return filas(db,"""SELECT id numero,clave,serie,fecha,total,estado,cajero_id,cliente_id FROM venta
                     WHERE (?='admin' OR cajero_id=?) AND (? IS NULL OR cajero_id=?) AND (? IS NULL OR cliente_id=?)
                     AND (? IS NULL OR id=?) AND fecha BETWEEN ? AND ? ORDER BY id DESC""",
                     u["rol"],u["id"],cajero_id,cajero_id,cliente_id,cliente_id,numero,numero,desde.isoformat(),hasta.isoformat()+"T23:59:59~")

@app.get("/ventas/{clave}/comprobante",tags=["Ventas"],responses={200:{"content":{"application/pdf":{}}}})
def comprobante(clave:m.Texto,u=caja):
    with transaccion() as db:
        v=s.venta_por_clave(db,u,clave)
        s.exigir(v["estado"]=="confirmada","Confirme primero la venta")
        c=s.comprobante(db,v)
    def usd(x):
        return f"USD {x/100:.2f}"
    lineas=[c["local"],c["fecha"],f"Cajero: {c['cajero_nombre']}",f"Cliente: {c['cliente_nombre'] or 'Consumidor no identificado'}"]
    lineas.extend(f"{l['nombre']} × {l['cantidad']} | unitario {usd(l['precio'])} | descuento {usd(l['descuento'])} | impuesto incluido {usd(l['impuesto'])} | total {usd(l['total'])}" for l in c["lineas"])
    lineas.extend(f"{p['medio']}: {usd(p['aplicado'])}" for p in c["pagos"])
    lineas.extend([f"Total: {usd(c['total'])}",f"Cambio: {usd(c['cambio'])}"])
    return descargar(f"Comprobante interno {c['serie']}-{c['numero']}",lineas,f"comprobante-{c['numero']}")

@app.post("/ventas/{clave}/devoluciones",tags=["Ventas"],status_code=201)
def devolucion(clave:m.Texto,data:m.Devolucion,u=admin):
    with transaccion() as db:
        return s.devolver(db,u,s.venta_por_clave(db,u,clave),data)

def rendir(titulo,datos,formato,filtros):
    fecha=s.ahora()
    if formato=="pdf":
        return descargar(titulo,[f"Generado: {fecha}",*filtros,*[", ".join(f"{k}: {v}" for k,v in r.items()) for r in datos]],"reporte")
    return {"generado":fecha,"datos":datos}

Formato=Literal["json","pdf"]
RESP_PDF={200:{"content":{"application/pdf":{}}}}

@app.get("/reportes/inventario",tags=["Reportes"],responses=RESP_PDF)
def reporte_inventario(categoria:str="",ubicacion:str="",formato:Formato="json",u=bodega):
    with transaccion() as db:
        datos=[vista_producto(r,u) for r in inventario(db,"",categoria,ubicacion)]
    return rendir("Inventario",datos,formato,[f"Categoría: {categoria or 'todas'}",f"Ubicación: {ubicacion or 'todas'}"])

@app.get("/reportes/ventas",tags=["Reportes"],responses=RESP_PDF)
def reporte_ventas(desde:date,hasta:date,categoria:str="",formato:Formato="json",u=admin):
    s.exigir(desde<=hasta,"Rango de fechas inválido")
    a,b=desde.isoformat(),hasta.isoformat()+"T23:59:59~"
    with transaccion() as db:
        datos=filas(db,"""WITH operacion AS (
            SELECT l.producto_id,l.nombre,l.categoria,l.cantidad vendidas,l.total bruto,0 devueltas,0 reembolsado
            FROM venta_linea l JOIN venta v ON v.id=l.venta_id WHERE v.estado='confirmada' AND v.fecha BETWEEN ? AND ?
            UNION ALL
            SELECT l.producto_id,l.nombre,l.categoria,0,0,d.cantidad,d.total
            FROM devolucion_linea d JOIN venta_linea l ON l.id=d.venta_linea_id JOIN devolucion r ON r.id=d.devolucion_id WHERE r.fecha BETWEEN ? AND ?)
            SELECT producto_id,nombre,categoria,SUM(vendidas) vendidas,SUM(bruto) ventas_centavos,SUM(devueltas) devueltas,
            SUM(reembolsado) devoluciones_centavos,SUM(bruto-reembolsado) neto_centavos FROM operacion WHERE categoria LIKE ?
            GROUP BY producto_id,nombre,categoria ORDER BY categoria,nombre""",a,b,a,b,f"%{categoria}%")
    return rendir("Ventas y devoluciones",datos,formato,[f"Desde {desde} hasta {hasta}",f"Categoría: {categoria or 'todas'}"])

@app.get("/reportes/cierres",tags=["Reportes"],responses=RESP_PDF)
def reporte_cierres(caja_codigo:str="",turno_id:int|None=None,cajero_id:int|None=None,formato:Formato="json",u=admin):
    with transaccion() as db:
        filas_cierre=filas(db,"""SELECT c.*,t.caja,t.usuario_id FROM cierre c JOIN turno t ON t.id=c.turno_id
            WHERE t.caja LIKE ? AND (? IS NULL OR t.id=?) AND (? IS NULL OR t.usuario_id=?) ORDER BY c.id""",
            f"%{caja_codigo}%",turno_id,turno_id,cajero_id,cajero_id)
        datos=[{**r,"totales":json.loads(r["totales"])} for r in filas_cierre]
    return rendir("Cierres de caja",datos,formato,[f"Caja: {caja_codigo or 'todas'} | Turno: {turno_id or 'todos'} | Cajero: {cajero_id or 'todos'}"])

@app.get("/reportes/clientes",tags=["Reportes"])
def frecuentes(desde:date,hasta:date,orden:Literal["compras","neto"]="compras",u=admin):
    s.exigir(desde<=hasta,"Rango de fechas inválido")
    a,b=desde.isoformat(),hasta.isoformat()+"T23:59:59~"
    campo="compras" if orden=="compras" else "neto"
    with transaccion() as db:
        return filas(db,f"""WITH actividad AS (
          SELECT cliente_id,1 compra,total importe FROM venta WHERE estado='confirmada' AND fecha BETWEEN ? AND ?
          UNION ALL
          SELECT v.cliente_id,0,-d.total FROM devolucion d JOIN venta v ON v.id=d.venta_id WHERE d.fecha BETWEEN ? AND ?)
          SELECT c.id,c.nombres,c.preferencias,SUM(a.compra) compras,SUM(a.importe) neto
          FROM actividad a JOIN cliente c ON c.id=a.cliente_id GROUP BY c.id ORDER BY {campo} DESC,c.id""",a,b,a,b)

@app.get("/auditoria",tags=["Configuración"])
def auditoria(usuario_id:int|None=None,operacion:str="",desde:date=date.min,hasta:date=date.max,u=admin):
    with transaccion() as db:
        return filas(db,"SELECT * FROM auditoria WHERE (? IS NULL OR usuario_id=?) AND operacion LIKE ? AND fecha BETWEEN ? AND ? ORDER BY id DESC",
                     usuario_id,usuario_id,f"%{operacion}%",desde.isoformat(),hasta.isoformat()+"T23:59:59~")

from . import respaldos

@app.post("/respaldos",tags=["Operación"],status_code=201)
def crear_respaldo(u=tecnico):
    return respaldos.respaldar(u["nombre"])

@app.get("/respaldos",tags=["Operación"])
def consultar_respaldos(u=tecnico):
    return respaldos.eventos()
