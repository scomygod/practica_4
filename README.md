# Sistema de gestión de minimercado

Universidad Politécnica Salesiana · Ingeniería de Software · T02.03 · Grupo 09  
Rafael Prieto, Adrian Lazo y Juan José Abril

Backend para un local con FastAPI, SQLite y Swagger UI. La [trazabilidad](docs/trazabilidad.md) relaciona los requisitos de la T02.01 y el diseño de la T02.02 con los servicios.

## Ejecutar en Windows con PowerShell

Instala Python 3.13 desde [python.org](https://www.python.org/downloads/windows/) y abre PowerShell en la carpeta que contiene `requirements.txt`. Si descargaste el ZIP de GitHub, extráelo primero.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.operacion crear-admin administrador
.\.venv\Scripts\python.exe -m uvicorn app.controladores:app --host 127.0.0.1 --port 8000
```

Crea el administrador una sola vez. En los siguientes arranques, ejecuta el último comando. Con el servidor abierto, entra en [Swagger UI](http://127.0.0.1:8000/docs). Estos comandos usan el Python del entorno virtual directamente, sin activar ningún script de PowerShell.

## Ejecutar en macOS o Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.operacion crear-admin administrador
python -m uvicorn app.controladores:app --host 127.0.0.1 --port 8000
```

Se verificó con Python 3.13. El primer comando de administración solicita una contraseña de al menos 10 caracteres. La base local se crea en `datos/minimercado.sqlite`. Abre [Swagger UI](http://127.0.0.1:8000/docs). El contrato de la API se publica en `/openapi.json`.

## Endpoints principales

Swagger UI en [`/docs`](http://127.0.0.1:8000/docs) muestra los esquemas, parámetros y respuestas. El contrato completo se puede descargar desde [`/openapi.json`](http://127.0.0.1:8000/openapi.json). Las operaciones protegidas usan `Authorization: Bearer <access_token>`. En Swagger, inicia sesión con `POST /sesiones` y pega el valor de `access_token` en **Authorize**.

| Área | Métodos y rutas | Roles principales |
| --- | --- | --- |
| Sesión | `POST /sesiones` | Cuenta activa |
| Administración | `POST /usuarios`, `PUT /usuarios/{id}`, `PUT /configuracion`, `GET /auditoria` | Administración |
| Catálogo | `GET /productos`, `POST /productos`, `PUT /productos/{id}`, `GET /productos/{id}/etiqueta` | Consulta por roles comerciales, creación y edición por administración |
| Compras | `POST /proveedores`, `POST /pedidos`, `GET /pedidos/{id}`, `POST /pedidos/{id}/{accion}` | Compras y administración, consulta de pedido también para bodega |
| Inventario | `POST /recepciones/{pedido_id}`, `GET /productos/{id}/kardex`, `POST /ajustes` | Bodega y administración |
| Clientes | `POST /clientes`, `GET /clientes`, `GET /clientes/{id}/historial` | Caja y administración |
| Ventas | `PUT /ventas/{clave}`, `GET /ventas/{clave}/total`, `POST /ventas/{clave}/confirmacion`, `GET /ventas/{clave}/comprobante` | Caja y administración |
| Devoluciones | `POST /ventas/{clave}/devoluciones` | Administración |
| Caja | `POST /turnos`, `GET /turnos/{id}/arqueo`, `POST /turnos/{id}/cierre` | Caja y administración |
| Reportes | `GET /reportes/inventario`, `GET /reportes/ventas`, `GET /reportes/cierres`, `GET /reportes/clientes` | Administración, reporte de inventario también para bodega |
| Respaldos | `POST /respaldos`, `GET /respaldos` | Administración técnica |

Los reportes de inventario, ventas y cierres admiten `formato=pdf`. El reporte de ventas requiere `desde` y `hasta` en formato `AAAA-MM-DD`.

## Probar una venta en Swagger

Usa la cuenta de administración que creaste al arrancar. En Swagger elige **Try it out** para enviar cada solicitud. Los identificadores del ejemplo corresponden a una base nueva. Sustitúyelos por los identificadores devueltos por tu instalación. Para repetir todo el recorrido en la misma base, cambia los códigos, la caja, la clave de venta y los números de documentos.

| Paso | Solicitud | Datos de ejemplo |
| --- | --- | --- |
| 1 | `POST /sesiones` | `{"nombre":"administrador","clave":"<tu contraseña>"}`. Copia el token en **Authorize**. |
| 2 | `POST /productos` | `{"codigo":"AGUA-01","barras":"123456","nombre":"Agua","categoria":"Bebidas","precio":"2.50"}` |
| 3 | `POST /proveedores` | `{"identificacion":"PROV-01","nombre":"Proveedor de prueba"}` |
| 4 | `POST /pedidos` | `{"numero":"PED-01","proveedor_id":1,"fecha":"2026-12-21","lineas":[{"producto_id":1,"cantidad":5,"costo":"1.00"}]}`. Guarda el `id` del pedido y el `id` de su línea. |
| 5 | `POST /pedidos/{id}/{accion}` | Usa el ID del pedido y `accion=enviar`. |
| 6 | `POST /recepciones/{pedido_id}` | `{"documento":"REC-01","fecha":"2026-12-21","lineas":[{"pedido_linea_id":1,"cantidad":5}]}` |
| 7 | `POST /turnos` | `{"caja":"CAJA-01","fondo":"10.00"}` |
| 8 | `PUT /ventas/{clave}` | Usa `clave=demo-01` y envía `{"turno_id":1,"lineas":[{"producto_id":1,"cantidad":1}]}`. |
| 9 | `GET /ventas/{clave}/total` | Usa `demo-01`. El total esperado es `250` centavos. |
| 10 | `POST /ventas/{clave}/confirmacion` | Con la misma clave, envía `{"total":"2.50","pagos":[{"medio":"efectivo","aplicado":"2.50","entregado":"3.00"}]}`. El cambio esperado es `50` centavos. |
| 11 | `GET /ventas/{clave}/comprobante` | Descarga el PDF del comprobante interno con `demo-01`. |

Después de confirmar, `GET /productos` debe mostrar cuatro unidades y `GET /turnos/{id}/arqueo` debe mostrar `1250` centavos de efectivo esperado. Para cerrar el turno con esos datos, envía `{"contado":"12.50"}` a `POST /turnos/{id}/cierre`. Si repites la confirmación con la misma clave, recibirás el mismo comprobante.

Introduce montos en USD decimal, por ejemplo `"2.50"`. La API responde con valores monetarios en centavos enteros. Los comprobantes muestran los valores en USD. Las tasas de impuesto distintas de cero deben configurarse antes de asignarlas a productos.

## Capas y transacciones

`modelos.py` valida el contrato. `controladores.py` recibe las peticiones y verifica las sesiones. `servicios.py` aplica las reglas de negocio. `repositorio.py` y `esquema.sql` gestionan almacenamiento y transacciones. Algunos servicios CRUD pequeños se coordinan en el controlador.

La SDD propone bloquear las filas antes de confirmar. SQLite serializa las escrituras con `BEGIN IMMEDIATE`, que cubre la validación de existencias y el registro de venta, pago, comprobante y kardex en la misma transacción. Se eligió para ejecutar la práctica localmente sin un servidor de base de datos. La numeración de comprobante utiliza la serie histórica y el identificador único de la venta. Para perecederos se usa el lote vigente con vencimiento más cercano.

## HTTPS y respaldos

El arranque anterior es para demostración en el mismo equipo. Para acceso por la red, configura HTTPS usando certificados válidos. Puedes iniciar Uvicorn con `--ssl-keyfile ruta/privkey.pem --ssl-certfile ruta/fullchain.pem`, o usar un proxy inverso que termine TLS. Excluye del repositorio las claves, la base y los respaldos.

Configura `MINIMERCADO_CLAVE_RESPALDO` con una clave Fernet guardada fuera del repositorio. Genera una mediante `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`. El rol técnico puede ejecutar `POST /respaldos` y consultar el historial en `GET /respaldos`. `MINIMERCADO_RESPALDOS` permite indicar un directorio protegido. Conserva la clave separada de las copias.

Para ejecutar el respaldo diario, programa el comando de operación local `python -m app.operacion respaldo-programado` bajo la cuenta del servicio, con la clave disponible en el entorno protegido, usando el programador del sistema. La frecuencia y la conservación dependen del entorno donde se instale el servicio.

Para restaurar, detén el servidor y ejecuta `python -m app.operacion restaurar usuario_tecnico ID --servidor-detenido`. El comando solicita la clave de la cuenta técnica y valida referencias, integridad y saldos contra el kardex antes de restaurar. La bitácora se guarda fuera de la base. Después de la restauración, cada usuario debe iniciar sesión de nuevo.

## Verificación

En Windows, ejecuta las pruebas desde PowerShell.

```powershell
.\.venv\Scripts\python.exe -m tests.aceptacion
```

En macOS o Linux, con el entorno virtual activo, usa este comando.

```bash
python -m tests.aceptacion
```

El script crea una base temporal y ejecuta escenarios representativos P-01 a P-08, incluida la competencia por la última unidad. La [matriz](docs/trazabilidad.md) identifica las mediciones de despliegue y de interfaz que siguen pendientes.

## Pruebas unitarias y cobertura

Con el entorno virtual creado, instala las dependencias de prueba y ejecuta la suite con cobertura. En Windows usa `.\.venv\Scripts\python.exe` en lugar de `python`.

```bash
python -m pip install -r requirements-dev.txt
python -m tests.cobertura
```

El comando ejecuta las pruebas de `pytest`, `unittest` y `doctest`, muestra la cobertura de líneas, ramas y métodos, y genera `htmlcov/index.html`. Falla si alguna prueba falla o si los métodos cubiertos bajan del 60 %. Un método cuenta como cubierto si las pruebas ejecutan al menos una de sus líneas.

Para usar solo `unittest`, que incluye las clases `TestCase` y los doctest, ejecuta `python -m unittest discover -s tests/unit -t .`. El uso de IA está documentado en el [anexo](docs/anexo_ia.md).
