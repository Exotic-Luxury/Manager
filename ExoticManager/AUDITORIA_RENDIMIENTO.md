# Auditoría de rendimiento de ExoticManager

**Fecha de ejecución:** 22 de diciembre de 2026 (America/Bogota).

## Alcance y resultado

Se midieron las consultas efectivamente ejecutadas por los endpoints REST, los planes de acceso de PostgreSQL y la latencia HTTP bajo concurrencia. La auditoría se realizó en staging mediante dos réplicas ASGI y empresas sintéticas, con PostgreSQL 17, Redis y la pasarela HTTPS existente.

La comparación verificó **202 respuestas JSON idénticas** antes y después de las correcciones. En esos escenarios se redujo el número de consultas de **1.647 a 1.005 (39,0 %)**, conservando la estructura snake_case, la paginación y los controles de acceso.

Se utilizaron 94 colecciones REST con páginas de 1 y 100 registros, 12 consultas directas y un escenario adicional con 100 vínculos de carpeta. Se seleccionó para cada colección la empresa sintética activa con mayor población disponible. Las mediciones internas utilizaron DRF con un usuario administrador autenticado para aislar el costo de consultas y serialización. Las pruebas HTTP posteriores utilizaron sesiones reales y TLS. El volumen y la composición son reproducibles, aunque difieren de los de una empresa productiva.

## 1. Cuellos de botella corregidos

| Ruta o componente | Hallazgo medido | Solución |
|---|---|---|
| Facturas de venta y compra | Una consulta de documento físico por factura; hasta 105–106 consultas por página. | Carga de la relación inversa uno a uno mediante `select_related`, junto con la carga existente de líneas y las anotaciones de saldos. |
| Carpetas y recurrencias | Una consulta del registro referenciado y otra de empresa por fila en ciertos listados. | Resolución de etiquetas por lote, agrupadas por empresa y modelo, respetando los registros previamente autorizados. |
| Asientos, documentos especializados y transferencias | Consultas repetidas de contabilizaciones originales y reversos. | Anotaciones SQL comunes para ambos identificadores, con los mismos criterios de selección y orden. |
| Activos, inversiones, capital, cuentas especiales y terceros de nómina y gastos | Agregados de saldo repetidos por registro y campo. | Subconsultas de agregación por empresa, dimensión y cuenta contable, y reutilización del cálculo durante la serialización. |
| Producción | Consulta de la capa de costo por línea. | Carga de líneas con el costo anotado. |
| Resumen | Un COUNT separado por cada módulo visible. | Unión de agregados de los módulos autorizados en un único viaje a PostgreSQL, con valor cero para módulos vacíos. |
| Panel financiero | Construcción de filas de cartera para presentar únicamente totales vencidos. | Agregación SQL del saldo vencido a partir del mismo selector de cartera histórica. |
| Creación de documentos | Doble bloqueo/verificación de la empresa y cálculo reiterado de líneas nuevas, totales de recargos y valoración. | El servicio de creación reutiliza el bloqueo transaccional existente y las líneas ya calculadas. Las consultas de serialización repetidas se reutilizan y la contabilización sigue validando las líneas al confirmar. |
| Monedas y webhooks | Inicialización reiterada del catálogo de monedas y varias consultas independientes para cada evento saliente. | Inserción solo de monedas faltantes, resolución de moneda base con sus datos relacionados, selección de suscripciones elegibles en una consulta y publicación WebSocket en una sola transición síncrona/asíncrona. |
| Catálogos, historial y libro mayor | Planes con ordenamientos completos, lectura de filas innecesarias y paginación profunda costosa. | Índices compuestos que inician por empresa y paginación profunda mediante selección ordenada de identificadores dentro de la misma consulta. |

### Consultas por solicitud

| Escenario | Antes | Después | Reducción |
|---|---:|---:|---:|
| Facturas de venta, 100 filas | 105 | 5 | 95,2 % |
| Facturas de compra, 100 filas | 106 | 6 | 94,3 % |
| Vínculos de carpeta, 100 filas | 205 | 6 | 97,1 % |
| Asientos contables, 15 filas | 37 | 7 | 81,1 % |
| Inversiones | 17 | 4 | 76,5 % |
| Resumen | 27 | 5 | 81,5 % |
| Órdenes de producción, 3 filas | 18 | 5 | 72,2 % |
| Creación de cliente | 18 | 15 | 16,7 % |
| Edición de cliente | 17 | 14 | 17,6 % |
| Creación de factura de una línea | 112 | 79 | 29,5 % |
| Contabilización de factura de una línea | 102 | 90 | 11,8 % |

Las consultas de escritura se midieron en la empresa sintética de auditoría y se conservaron sus asientos para verificar su integridad. La comparación de payloads de lectura se realizó sobre empresas sin modificaciones de sus registros de negocio durante la medición.

## 2. Optimización de PostgreSQL

Se crearon seis índices mediante migraciones concurrentes de Django. PostgreSQL confirmó su estado válido. Los índices de los cuatro catálogos utilizan el orden `business_id, name, id`, el del historial utiliza `business_id, created_at DESC, id`, y el del libro mayor utiliza `business_id, effective_date, reference, id` condicionado a contabilizaciones finalizadas.

Se mantuvieron los índices de búsqueda estricta por Code, ItemCode y Reference. Las restricciones y triggers contables permanecen activos. El uso de `AddIndexConcurrently` permite crear los índices fuera de una transacción de migración global. [Documentación de Django](https://docs.djangoproject.com/en/6.0/ref/contrib/postgres/operations/).

Las páginas profundas a partir de 1.000 posiciones seleccionan únicamente las claves ordenadas mediante un subquery y consultan los registros de la página dentro de la misma sentencia SQL. El número de página, el total, los enlaces de navegación y el orden por nombre e identificador se conservan. La técnica aprovecha la capacidad de los índices B-tree de proporcionar filas en el orden solicitado. [PostgreSQL 17, índices y ORDER BY](https://www.postgresql.org/docs/17/indexes-ordering.html).

| Consulta (25 filas) | Antes (ms) | Después (ms) | Acceso posterior |
|---|---:|---:|---|
| Clientes, primera página | 3.570 | 0.110 | customer_business_name_idx |
| Clientes, posición 4.000 | 9.540 | 1.764 | customer_business_name_idx |
| Clientes, código exacto | 0.065 | 0.072 | customer_business_code_idx |
| Proveedores, primera página | 0.307 | 0.041 | supplier_business_name_idx |
| Productos, primera página | 0.340 | 0.072 | inventory_business_name_idx |
| Servicios, primera página | 0.545 | 0.055 | noninventory_business_name_idx |
| Facturas de venta (SELECT principal) | 4.023 | 4.567 | sales_invoices_ref_idx |
| Facturas de compra (SELECT principal) | 2.879 | 4.312 | purchase_invoices_ref_idx |
| Libro mayor, primera página | 1.393 | 0.227 | posting_business_order_idx |
| Historial, primera página | 6.328 | 0.261 | audit_business_order_idx |

El plan de la página profunda de clientes pasó de ordenar las 6.612 filas de la empresa a seleccionar las claves mediante el índice y recuperar los registros de la página por su clave primaria. Los planes de las facturas muestran un costo algo mayor para el SELECT principal debido a la unión adicional; desapareció la consulta individual por factura. Los seis índices sumaron aproximadamente 2,05 MiB en staging.

Los tiempos de EXPLAIN ANALYZE corresponden a la sentencia de obtención de datos. La latencia HTTP incluye además autenticación, permisos, recuento de paginación, consultas relacionadas, serialización y transferencia.

## 3. Pruebas de carga

El ensayo mixto reproduce la calificación de fase 6 con 20 sesiones editoras, 40 operaciones por sesión, 5.000 clientes iniciales, 500 proveedores, 1.000 servicios, 600 productos y 360 contabilizaciones. Incluye listados, búsqueda exacta, detalle, informes, altas y ediciones, contabilización simultánea, idempotencia y conflictos de versión. El ensayo posterior utiliza el mismo dataset sintético con el crecimiento generado por el primer ensayo.

El escenario adicional realiza lecturas con 20 y 40 cadenas de solicitudes concurrentes, utilizando 20 sesiones reales de consulta. Se ejecuta sobre la empresa sintética de carga preexistente y sus datos permanecen estables entre ambas mediciones. Incluye páginas de 100 facturas, página profunda de clientes, historial, libro mayor, búsqueda y cinco consultas de informes y resumen.

### Carga mixta (20 sesiones)

| Operación p95 (ms) | Inicial | Optimizada | Confirmación |
|---|---:|---:|---:|
| Listados paginados | 223.94 | 187.08 | 172.35 |
| Escrituras CRUD | 687.41 | 605.92 | 615.68 |
| Crear factura | 1525.64 | 1281.54 | 1222.02 |
| Contabilizar factura | 2628.68 | 2741.61 | 2740.14 |
| Búsqueda exacta | 198.08 | 203.16 | 223.88 |
| Detalle de cliente | 142.90 | 146.16 | 187.62 |
| Balance de comprobación | 165.50 | 201.46 | 166.60 |
| Carrera idempotente | 96.76 | 115.18 | 98.74 |
| Carrera de versión | 26.19 | 28.27 | 26.29 |
| Autenticación | 254.78 | 263.46 | 255.51 |

| Rendimiento de la carga mixta | Inicial | Optimizada | Confirmación |
|---|---:|---:|---:|
| Solicitudes/s | 97.03 | 101.04 | 98.30 |
| Errores inesperados | 0 | 0 | 0 |
| Meta listados ≤ 300 ms y CRUD ≤ 700 ms | Cumplida | Cumplida | Cumplida |

Las tres ejecuciones procesaron 960 solicitudes mixtas, 40 de creación y contabilización y 12 de concurrencia cada una. Las dos mediciones posteriores cumplieron las metas establecidas. El p95 de creación de factura disminuyó, mientras que la contabilización simultánea de 20 facturas dentro de una empresa se mantuvo alrededor de 2,7 s. El muestreo de PostgreSQL registró 67 observaciones de sesiones activas esperando bloqueos de tupla o transacción, coherentes con la serialización de escrituras contables dentro de la empresa. Las consultas de contabilización bajaron de 102 a 90; no se observó una reducción de su latencia p95 concurrente.

### Carga intensiva de lectura

| Concurrencia | Antes (solic./s) | Optimizada (solic./s) | Confirmación (solic./s) | Errores |
|---|---:|---:|---:|---:|
| 20 | 50.67 | 64.85 | 62.05 | 0 |
| 40 | 48.93 | 64.86 | 59.11 | 0 |

| Endpoint (p95, ms) | 20 inicial | 20 optimizada | 20 confirmación | 40 inicial | 40 optimizada | 40 confirmación |
|---|---:|---:|---:|---:|---:|---:|
| Historial | 487.29 | 765.26 | 367.88 | 1014.08 | 1289.24 | 1280.35 |
| Clientes, página profunda | 425.14 | 413.95 | 2186.51 | 4327.46 | 1174.86 | 3911.63 |
| Clientes, primera página | 363.11 | 517.98 | 682.88 | 1395.71 | 1172.42 | 1613.60 |
| Panel financiero | 553.89 | 594.78 | 519.20 | 949.46 | 1223.58 | 1348.74 |
| Búsqueda exacta | 401.37 | 564.19 | 391.00 | 870.74 | 1339.58 | 1245.45 |
| Libro mayor | 517.42 | 715.65 | 565.11 | 920.58 | 1335.83 | 1319.09 |
| Productos de inventario | 356.58 | 584.20 | 375.97 | 760.21 | 1222.94 | 1154.21 |
| Cartera | 483.86 | 832.16 | 620.80 | 1113.28 | 1290.33 | 1423.80 |
| Contabilizaciones | 514.85 | 673.23 | 802.54 | 1013.45 | 1153.44 | 1304.56 |
| Facturas de compra, 100 | 1649.67 | 771.05 | 1590.95 | 2931.80 | 1385.93 | 2215.75 |
| Recibos | 532.90 | 574.74 | 914.11 | 1027.53 | 1367.71 | 1253.17 |
| Facturas de venta, 100 | 1682.34 | 674.78 | 1585.99 | 2867.60 | 1246.26 | 2603.90 |
| Facturas de venta, 25 | 627.60 | 578.32 | 535.80 | 1272.81 | 1303.21 | 1298.35 |
| Servicios | 461.40 | 412.64 | 483.76 | 789.89 | 1143.59 | 1140.16 |
| Resumen | 593.49 | 469.53 | 422.21 | 1069.97 | 1319.18 | 1187.98 |
| Proveedores | 444.46 | 618.40 | 255.80 | 862.98 | 959.78 | 1140.15 |
| Balance | 546.38 | 508.26 | 534.85 | 800.68 | 1287.35 | 1295.42 |

En 20 cadenas de lectura, el rendimiento pasó de 50,67 solicitudes/s a 64,85 y 62,05 en las dos repeticiones. En 40 cadenas pasó de 48,93 a 64,86 y 59,11 solicitudes/s. Las páginas de 100 facturas fueron las que más redujeron su costo SQL y mejoraron su p95 en ambas ejecuciones de 40 cadenas. Los resultados individuales muestran variación y aumentos de p95 en algunos endpoints, especialmente cartera e informes, al procesar un mayor número de solicitudes por segundo. La mejora de planes y del número de consultas está reproducida; la latencia de cola de la prueba bajo carga no mejoró uniformemente en todas las rutas.

En total, se completaron 9.156 solicitudes de negocio de las tres rondas mixtas y las tres rondas de lectura, sin errores inesperados (excluyendo 240 solicitudes de autenticación).

## 4. Integridad, regresión y despliegue

| Verificación | Resultado |
|---|---|
| Regresión completa del incremento previo a la optimización final de paginación | 188/188 aprobadas en PostgreSQL |
| Regresión final de rendimiento, plataforma y seguridad | 67/67 aprobadas, incluidas las cinco pruebas de rendimiento y las 27 de seguridad |
| Comparación de respuestas REST | 202 de 202 iguales |
| Ruff y mypy | Sin errores (473 archivos tipados) |
| Validación de esquema OpenAPI | Aprobada |
| Migraciones de índices | Seis aplicadas y verificadas en staging y local |
| Contabilizaciones previas en staging | 933 de 96 empresas intactas |
| Contabilizaciones totales de staging | 1355 de 97 empresas, cero contabilizaciones inválidas |

En cada una de las tres cargas mixtas se contrastaron en PostgreSQL 160 altas de clientes con versión 2, un único cliente para la carrera idempotente y 20 facturas confirmadas con exactamente 20 contabilizaciones finalizadas y 20 eventos de dominio. En total fueron 480 clientes y 60 facturas de carga, además de los registros de preparación y perfilado de escrituras.

Se deshabilitaron los 21 usuarios y la empresa sintética empleados por la auditoría. Se retiraron las 20 membresías temporales de lectura de la empresa de carga anterior. Los datos de las 96 empresas previas coinciden exactamente con su verificación inicial.

La instancia local en el puerto 8010 recibió las seis migraciones de índices, se reinició y devolvió OK en readiness. Su comprobación del libro mayor antes y después coincidió exactamente. Staging aplica los mismos índices y el código optimizado en las dos réplicas y los workers.

## 5. Alcance y condiciones de medición

La capacidad observada corresponde al staging local, que comparte recursos del host con otros servicios. Los índices, presupuestos de consultas y comparación de respuestas se verificaron directamente en PostgreSQL y DRF. Las latencias de concurrencia dependen también del costo de serialización, la CPU disponible y la red. El bloqueo por empresa durante las escrituras sigue protegiendo la consistencia transaccional y la numeración contable.

No se modificaron los límites de autorización, el aislamiento por empresa ni el contrato JSON. Se conservaron las verificaciones de identidad y credenciales vigentes al adquirir los bloqueos de escritura. Se requiere medir los volúmenes y la infraestructura de producción cuando existan datos reales autorizados para calificación.

## 6. Evidencia y reproducción

| Evidencia | Ruta |
|---|---|
| Perfil DRF inicial | `var/performance-audit/profile-before.json` |
| Perfil DRF final | `var/performance-audit/profile-verified.json` |
| Escenario adicional de carpeta y cartera | `var/performance-audit/extra-before.json` y `var/performance-audit/extra-verified.json` |
| Planes PostgreSQL | `var/performance-audit/plans-before.json` y `var/performance-audit/plans-verified.json` |
| Índices verificados | `var/performance-audit/indexes-verified.txt` |
| Perfil de escrituras | `var/performance-audit/write-before.json` y `var/performance-audit/write-after.json` |
| Carga mixta | `var/performance-audit/mixed-before.json`, `var/performance-audit/mixed-after.json` y `var/performance-audit/mixed-confirmation.json` |
| Carga de lectura | `var/performance-audit/read-before.json`, `var/performance-audit/read-after.json` y `var/performance-audit/read-confirmation.json` |
| Conciliación y operaciones de carga | `var/performance-audit/ledger-summary.json` y `var/performance-audit/stage-run-verification.json` |
| Aplicación local | `var/performance-audit/local-verification.json` |
| Muestreo de esperas de PostgreSQL | `var/performance-audit/postgres-load-samples.txt` |
| Regresión PostgreSQL | `var/performance-audit/backend-final.log` |
| Regresión específica del incremento final | `var/performance-audit/targeted-final.log` |
| Código de regresión de rendimiento | `tests/test_performance.py` |
| Script mixto existente | `scripts/qualification/load.py` |
| Script de lectura concurrente | `scripts/qualification/read_load.py` |

La optimización utilizó las técnicas documentadas de carga anticipada, agregación y perfilado SQL de Django. [Optimización de consultas de Django](https://docs.djangoproject.com/en/6.0/topics/db/optimization/).

