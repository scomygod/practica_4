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

1. En `POST /sesiones`, ingresa el nombre y la contraseña inicial. Copia el `access_token` en **Authorize**.
2. Crea cuentas con `POST /usuarios` para compras, bodega, caja y administración técnica. Selecciona el rol pertinente al iniciar cada sesión.
3. Crea un producto, un proveedor y un pedido. Envía el pedido y registra una recepción para ingresar stock.
4. Abre un turno y guarda el borrador con una clave de intento que puedas reutilizar. Consulta el total. Envía la confirmación con la misma clave e importe aceptado. Para pagos externos, usa como referencia un identificador del recibo verificado por el cajero.
5. Descarga el comprobante interno y realiza el arqueo y cierre. Para imprimir un PDF, ábrelo en el visor del navegador.
6. Usa los reportes para contrastar los efectos en inventario, ventas y caja.

Introduce montos en USD decimal, por ejemplo `"2.50"`. La respuesta API expresa los montos en centavos enteros, por ejemplo `250`. Los comprobantes imprimen los valores en USD. Los reportes numéricos indican sus montos en centavos. En el catálogo, una tasa de impuesto debe figurar previamente en la configuración.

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
