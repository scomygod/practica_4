from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from pydantic import BaseModel, Field, StringConstraints

Texto = Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=200)]
Dinero = Annotated[Decimal,Field(ge=0,le=10000000,decimal_places=2)]
Cantidad = Annotated[int,Field(gt=0,le=1000000,strict=True)]
Porcentaje = Annotated[Decimal,Field(gt=0,le=100,decimal_places=4)]
Medio = Literal["efectivo","tarjeta","transferencia"]
Rol = Literal["admin","compras","bodega","cajero","tecnico"]

class Usuario(BaseModel):
    nombre: Texto
    clave: Annotated[str,Field(min_length=10,max_length=200)] | None = None
    rol: Rol
    activo: bool = True
class Acceso(BaseModel):
    nombre: Texto
    clave: str = Field(max_length=200)
class Producto(BaseModel):
    codigo: Texto
    barras: Texto
    nombre: Texto
    categoria: Texto
    unidad: Texto = "unidad"
    costo: Dinero = Decimal(0)
    precio: Dinero
    impuesto: Annotated[Decimal,Field(ge=0,le=100,decimal_places=4)] = Decimal(0)
    minimo: int = Field(default=0,ge=0)
    activo: bool = True
    perecedero: bool = False
    ubicacion: Texto = "Pendiente"
class Configuracion(BaseModel):
    local: Texto
    serie: Texto
    medios: list[Medio] = Field(min_length=1,max_length=3)
    tasas: list[Annotated[Decimal,Field(ge=0,le=100,decimal_places=4)]] = Field(default_factory=lambda:[Decimal(0)],min_length=1)
class Promocion(BaseModel):
    producto_id: int
    porcentaje: Porcentaje
    inicio: datetime
    fin: datetime
class Proveedor(BaseModel):
    identificacion: Texto
    nombre: Texto
    contacto: Texto | None = None
    telefono: Texto | None = None
    correo: Texto | None = None
    direccion: Texto | None = None
    activo: bool = True
class PedidoLinea(BaseModel):
    producto_id: int
    cantidad: Cantidad
    costo: Dinero
class Pedido(BaseModel):
    numero: Texto
    proveedor_id: int
    fecha: date
    lineas: list[PedidoLinea] = Field(min_length=1)
class RecepcionLinea(BaseModel):
    pedido_linea_id: int
    cantidad: Cantidad
    lote: Texto | None = None
    vence: date | None = None
class Recepcion(BaseModel):
    documento: Texto
    fecha: date
    lineas: list[RecepcionLinea] = Field(min_length=1)
class Ajuste(BaseModel):
    lote_id: int
    diferencia: int
    motivo: Texto
    evidencia: Texto
class Cliente(BaseModel):
    identificacion: Texto
    nombres: Texto
    contacto: Texto | None = None
    preferencias: Texto | None = None
class Apertura(BaseModel):
    caja: Texto
    fondo: Dinero
class Motivo(BaseModel):
    motivo: Texto
class Movimiento(BaseModel):
    valor: Annotated[Dinero,Field(gt=0)]
    concepto: Texto
class Cierre(BaseModel):
    contado: Dinero
class VentaLinea(BaseModel):
    producto_id: int
    cantidad: Cantidad
class Borrador(BaseModel):
    turno_id: int
    cliente_id: int | None = None
    lineas: list[VentaLinea]
class Descuento(BaseModel):
    producto_id: int
    porcentaje: Porcentaje
class Pago(BaseModel):
    medio: Medio
    aplicado: Dinero
    entregado: Dinero | None = None
    referencia: Texto | None = None
class Confirmacion(BaseModel):
    total: Dinero
    pagos: list[Pago] = Field(min_length=1)
class DevLinea(BaseModel):
    venta_linea_id: int
    cantidad: Cantidad
    apta: bool
class Devolucion(BaseModel):
    turno_id: int
    medio: Medio
    motivo: Texto
    lineas: list[DevLinea] = Field(min_length=1)
