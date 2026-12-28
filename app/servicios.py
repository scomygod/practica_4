import hashlib
import hmac
import json
import secrets
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from .repositorio import editar, filas, insertar, uno

ZONA = ZoneInfo("America/Guayaquil")
MEDIOS = ("efectivo","tarjeta","transferencia")

class ErrorOperacion(Exception):
    def __init__(self, detalle, codigo=409):
        self.detalle, self.codigo = detalle,codigo

def exigir(condicion, detalle, codigo=409):
    """Lanza ErrorOperacion si la condición no se cumple.

    >>> exigir(True, "no falla")
    >>> try:
    ...     exigir(False, "Sin stock")
    ... except ErrorOperacion as e:
    ...     print(e.detalle, e.codigo)
    Sin stock 409
    """
    if not condicion:
        raise ErrorOperacion(detalle,codigo)

def ahora():
    return datetime.now(ZONA).isoformat(timespec="seconds")

def centavos(valor):
    """Convierte un importe en USD a centavos enteros.

    >>> centavos(Decimal("2.50"))
    250
    >>> centavos(Decimal("0.01"))
    1
    """
    return int(valor * 100)

def redondear(valor):
    """Redondea al entero más cercano; la mitad sube.

    >>> redondear(Decimal("2.5")), redondear(Decimal("2.4")), redondear(Decimal("0.5"))
    (3, 2, 1)
    """
    return int(valor.quantize(Decimal(1),rounding=ROUND_HALF_UP))

def registro(db, tabla, id):
    r = uno(db,f"SELECT * FROM {tabla} WHERE id=?",id)
    exigir(r,f"{tabla} {id} no existe",404)
    return r

def auditar(db,u,op,id,motivo=None):
    insertar(db,"auditoria",usuario_id=u["id"],fecha=ahora(),operacion=op,registro=str(id),motivo=motivo)

def hash_clave(clave, sal=None):
    sal = sal or secrets.token_hex(16)
    digest = hashlib.scrypt(clave.encode(),salt=bytes.fromhex(sal),n=16384,r=8,p=1)
    return f"{sal}:{digest.hex()}"

def validar_clave(clave, guardada):
    """Compara una contraseña con su hash guardado.

    >>> guardada = hash_clave("Clave segura 123", "00" * 16)
    >>> validar_clave("Clave segura 123", guardada)
    True
    >>> validar_clave("otra", guardada)
    False
    """
    return hmac.compare_digest(hash_clave(clave,guardada.split(":")[0]),guardada)

def lote(db,p,codigo,vence):
    previo = uno(db,"SELECT * FROM lote WHERE producto_id=? AND codigo=?",p,codigo)
    if previo:
        exigir(previo["vence"]==vence,"El vencimiento no coincide con el lote registrado")
        return previo["id"]
    return insertar(db,"lote",producto_id=p,codigo=codigo,vence=vence)

def mover_stock(db,u,lote_id,cantidad,**origen):
    r = registro(db,"lote",lote_id)
    exigir(r["saldo"]+cantidad>=0,f"Saldo insuficiente del lote {r['codigo']}")
    editar(db,"lote",lote_id,saldo=r["saldo"]+cantidad)
    insertar(db,"kardex",lote_id=lote_id,usuario_id=u["id"],fecha=ahora(),cantidad=cantidad,**origen)

def pedido_detalle(db,id):
    pedido = registro(db,"pedido",id)
    pedido["lineas"] = filas(db,"""SELECT l.*,COALESCE(SUM(r.cantidad),0) recibidas,
            l.cantidad-COALESCE(SUM(r.cantidad),0) pendientes FROM pedido_linea l
            LEFT JOIN recepcion_linea r ON r.pedido_linea_id=l.id WHERE l.pedido_id=? GROUP BY l.id""",id)
    return pedido

def recibir(db,u,id,data):
    p = pedido_detalle(db,id)
    exigir(p["estado"] in ("enviado","parcial"),"El pedido no admite recepciones")
    pendientes = {x["id"]:x for x in p["lineas"]}
    recibo = insertar(db,"recepcion",pedido_id=id,proveedor_id=p["proveedor_id"],
                      documento=data.documento,fecha=data.fecha.isoformat())
    for linea in data.lineas:
        detalle = pendientes.get(linea.pedido_linea_id)
        exigir(detalle and detalle["pendientes"]>=linea.cantidad,"La línea no pertenece al pedido o supera lo pendiente")
        detalle["pendientes"] -= linea.cantidad
        producto = registro(db,"producto",detalle["producto_id"])
        exigir(not producto["perecedero"] or (linea.lote and linea.vence),"El producto perecedero exige lote y vencimiento")
        exigir(bool(linea.lote)==bool(linea.vence),"Indique lote y vencimiento juntos")
        lid = lote(db,producto["id"],linea.lote or "_general",linea.vence.isoformat() if linea.vence else None)
        rid = insertar(db,"recepcion_linea",recepcion_id=recibo,pedido_linea_id=detalle["id"],lote_id=lid,cantidad=linea.cantidad)
        mover_stock(db,u,lid,linea.cantidad,recepcion_id=rid)
    editar(db,"pedido",id,estado="parcial" if any(x["pendientes"] for x in pendientes.values()) else "recibido")
    auditar(db,u,"recepcion_confirmada",recibo)
    return {"id":recibo,"pedido":pedido_detalle(db,id)}

def turno_abierto(db,u,id):
    turno = registro(db,"turno",id)
    exigir(u["rol"]=="admin" or turno["usuario_id"]==u["id"],"Pertenece a otro usuario",403)
    exigir(turno["estado"]=="abierto","El turno está cerrado")
    return turno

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

def venta_por_clave(db,u,clave):
    v = uno(db,"SELECT * FROM venta WHERE clave=?",clave)
    exigir(v,"Venta no encontrada",404)
    exigir(u["rol"]=="admin" or v["cajero_id"]==u["id"],"Venta de otro cajero",403)
    return v

def compra_pendiente(v):
    exigir(v["estado"]=="pendiente","La venta ya no está pendiente")
    return json.loads(v["borrador"])

def lotes_vendibles(db,id):
    return filas(db,"SELECT * FROM lote WHERE producto_id=? AND saldo>0 AND (vence IS NULL OR vence>=?) ORDER BY vence IS NULL, vence, id",id,ahora()[:10])

def cotizar(db,v):
    borrador = compra_pendiente(v)
    ahora_local = ahora()
    exigir(borrador["lineas"],"Agregue al menos un producto")
    lineas = []
    vistos = set()
    for entrada in borrador["lineas"]:
        id,cantidad = entrada["producto_id"],entrada["cantidad"]
        exigir(id not in vistos,"Agrupe las cantidades del mismo producto")
        vistos.add(id)
        p = registro(db,"producto",id)
        exigir(p["activo"],f"Producto inactivo: {p['nombre']}")
        lotes = lotes_vendibles(db,id)
        exigir(sum(x["saldo"] for x in lotes)>=cantidad,f"Stock insuficiente: {p['nombre']} ({p['codigo']})")
        promo = uno(db,"SELECT porcentaje FROM promocion WHERE producto_id=? AND inicio<=? AND fin>? ORDER BY id DESC LIMIT 1",id,ahora_local,ahora_local)
        pct = Decimal(borrador.get("descuentos",{}).get(str(id),promo["porcentaje"] if promo else "0"))
        bruto = p["precio"]*cantidad
        descuento = redondear(bruto*pct/100)
        neto = bruto-descuento
        tasa = Decimal(p["impuesto"])
        lineas.append(dict(producto_id=id,nombre=p["nombre"],categoria=p["categoria"],cantidad=cantidad,
                           precio=p["precio"],descuento=descuento,impuesto=redondear(neto*tasa/(100+tasa)),total=neto))
    return {"lineas":lineas,"total":sum(x["total"] for x in lineas)}

def comprobante(db,v):
    salida = {k:v[k] for k in ("id","serie","fecha","total","local","cajero_nombre","cliente_nombre","estado")}
    salida["numero"] = v["id"]
    salida["tipo"] = "Comprobante interno"
    salida["lineas"] = filas(db,"SELECT * FROM venta_linea WHERE venta_id=? ORDER BY id",v["id"])
    salida["pagos"] = filas(db,"SELECT medio,aplicado,entregado FROM pago WHERE venta_id=? ORDER BY id",v["id"])
    salida["cambio"] = sum((x["entregado"] or 0)-x["aplicado"] for x in salida["pagos"] if x["medio"]=="efectivo")
    return salida

def confirmar(db,u,clave,data):
    v = venta_por_clave(db,u,clave)
    if v["estado"]=="confirmada":
        return comprobante(db,v)
    turno_abierto(db,u,v["turno_id"])
    cotizacion = cotizar(db,v)
    total = cotizacion["total"]
    exigir(centavos(data.total)==total,{"mensaje":"Acepte el nuevo total antes de cobrar","total_centavos":total})
    exigir(sum(centavos(x.aplicado) for x in data.pagos)==total,"Los importes aplicados deben sumar el total")
    config = registro(db,"configuracion",1)
    medios = json.loads(config["medios"])
    for pago in data.pagos:
        exigir(pago.medio in medios,"Medio de pago deshabilitado")
        entregado = centavos(pago.entregado) if pago.entregado is not None else None
        aplicado = centavos(pago.aplicado)
        if pago.medio == "efectivo":
            exigir(entregado is not None and entregado>=aplicado,"Efectivo entregado insuficiente")
        else:
            exigir(pago.referencia and entregado is None,"Indique la referencia del pago externo verificado")
        insertar(db,"pago",venta_id=v["id"],medio=pago.medio,aplicado=aplicado,entregado=entregado,referencia=pago.referencia)
    for linea in cotizacion["lineas"]:
        det = insertar(db,"venta_linea",venta_id=v["id"],**linea)
        por_retirar = linea["cantidad"]
        for stock in lotes_vendibles(db,linea["producto_id"]):
            cantidad = min(stock["saldo"],por_retirar)
            mover_stock(db,u,stock["id"],-cantidad,venta_id=det)
            por_retirar -= cantidad
            if por_retirar==0:
                break
    cliente = registro(db,"cliente",v["cliente_id"])["nombres"] if v["cliente_id"] else None
    editar(db,"venta",v["id"],estado="confirmada",total=total,fecha=ahora(),serie=config["serie"],
           local=config["local"],cliente_nombre=cliente,cajero_nombre=registro(db,"usuario",v["cajero_id"])["nombre"])
    auditar(db,u,"venta_confirmada",v["id"])
    return comprobante(db,registro(db,"venta",v["id"]))

def devolver(db,u,v,data):
    exigir(v["estado"]=="confirmada","La venta no está confirmada")
    turno_abierto(db,u,data.turno_id)
    id = insertar(db,"devolucion",venta_id=v["id"],turno_id=data.turno_id,autoriza_id=u["id"],
                  medio=data.medio,motivo=data.motivo,total=0,fecha=ahora())
    total = 0
    for entrada in data.lineas:
        det = registro(db,"venta_linea",entrada.venta_linea_id)
        exigir(det["venta_id"]==v["id"],"La línea no pertenece al comprobante")
        previas = uno(db,"SELECT COALESCE(SUM(cantidad),0) n FROM devolucion_linea WHERE venta_linea_id=?",det["id"])["n"]
        limite = previas+entrada.cantidad
        exigir(limite<=det["cantidad"],"Cantidad devuelta superior a la original")
        importe = redondear(Decimal(det["total"])*limite/det["cantidad"])-redondear(Decimal(det["total"])*previas/det["cantidad"])
        dl = insertar(db,"devolucion_linea",devolucion_id=id,venta_linea_id=det["id"],cantidad=entrada.cantidad,apta=entrada.apta,total=importe)
        total += importe
        if entrada.apta:
            inicio = 0
            for salida in filas(db,"SELECT lote_id,-cantidad unidades FROM kardex WHERE venta_id=? ORDER BY id",det["id"]):
                fin = inicio+salida["unidades"]
                unidades = max(0,min(fin,limite)-max(inicio,previas))
                if unidades:
                    mover_stock(db,u,salida["lote_id"],unidades,devolucion_id=dl)
                inicio = fin
    if data.medio=="efectivo":
        exigir(arqueo(db,data.turno_id)["esperado"]>=total,"Efectivo insuficiente para el reembolso")
    editar(db,"devolucion",id,total=total)
    auditar(db,u,"devolucion",id,data.motivo)
    return registro(db,"devolucion",id)
