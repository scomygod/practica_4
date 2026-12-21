# Trazabilidad de requisitos y diseño

Fuentes de trabajo del Grupo 09

- T02.01, Especificación de requisitos de software, versión 1.0, 16 de noviembre de 2026.
- T02.02, Descripción de diseño de software, versión 1.0, 30 de noviembre de 2026.

| Requisitos | Diseño y servicios | Evidencia automatizada local |
|---|---|---|
| RF-01 a RF-04, RF-27 | DA-03. Sesiones, usuarios, catálogo, configuración y auditoría | P-01. Se probaron permisos, cinco fallos, bloqueo y unicidad. |
| RF-05 a RF-08, RF-11 | Clases de compras. Proveedor, pedido, recepción y lote | P-02. Se probaron recepción parcial y final, duplicado, exceso y datos del lote. |
| RF-09 a RF-12, RF-23 | Modelo de lotes, kardex, ajuste, etiqueta e informe de inventario | P-03. Se probaron ajuste, aprobación, consulta por barras y PDF. |
| RF-13 a RF-16, RF-26 | DA-01. Borrador, cotización, promoción, confirmación, comprobante y búsquedas | P-04. Se probaron variación de precio, pago mixto, reintento, FEFO y concurrencia. |
| RF-17 | DA-02. Devolución ligada al detalle original | P-05. Se probaron autorización, importe, exceso y restitución al lote. |
| RF-18 a RF-20, RF-25 | DA-02. Turnos, movimientos, cierres y reaperturas | P-06. Se probaron conciliación, saldo, bloqueo después del cierre, reapertura y PDF. |
| RF-21, RF-22, RF-24 | Clientes, historial y reportes basados en ventas confirmadas | P-07. Se probaron cliente, historial, permisos y neto con devoluciones. |
| RF-28, RNF-05 | DA-03. Copias cifradas, restauración y bitácora externa | P-08. Se ejecutó una restauración local, comprobando el kardex y la invalidación de sesiones. |
| RNF-03, RNF-04, RNF-07, RNF-09 | Hash scrypt con sal, sesión por inactividad, permisos por rol, transacciones y cambios de configuración | Pruebas locales de permisos, bloqueo, conservación del histórico, reintentos y confirmaciones simultáneas. HTTPS requiere configuración del entorno. |
| RNF-01, RNF-02, RNF-05 | Rendimiento, disponibilidad mensual y recuperación operativa | Pendientes las mediciones completas con carga representativa, datos de un año, disponibilidad y RTO/RPO en el entorno de instalación. |
| RNF-06, RNF-08 | Pruebas de usabilidad, teclado, lectores, impresión y navegadores | Pendientes las pruebas con operadores y la interfaz de caja. La T02.03 entrega el backend y Swagger. |

La implementación usa listas de permisos por los cinco roles de la SRS. Se mantienen los perfiles en el backend. Se eligió SQLite para la demostración y se conservó el requisito de atomicidad mediante la serialización de escrituras.
