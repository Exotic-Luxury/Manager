# Fase 0 — Validación de ManagerServer y base de ManagerWeb

Revisión del 18 de diciembre de 2026. El backend del commit `8556e79` se compiló con el SDK .NET 10.0.405. El frontend utiliza Nuxt 4.7.1, Nuxt UI 4.13.3, Node.js 22.24.0 y npm 11.21.3.

Se instaló el SDK de Microsoft en `~/.dotnet` y se añadió un enlace al ejecutable en `~/.local/bin`. El runtime Node y npm compatibles con las versiones del proyecto se instalaron en `~/.local/share/manager-web-runtime`. Se mantuvieron las fuentes del backend y del escritorio existentes.

## Resultados de la prueba de integración

El comando `npm run api:validate` de ManagerWeb ejecuta dos instancias independientes de ManagerServer (Desktop y Server) con carpetas de datos temporales y puertos libres. Prueba contratos OpenAPI, datos con nombres Unicode, CRUD descartable, paginación, autenticación y permisos. Las instancias se cierran y sus carpetas se eliminan tras la ejecución. El resultado fue **38 comprobaciones correctas y 6 diferencias conocidas**.

Las seis diferencias fueron corregidas durante la [fase siguiente](fase-1-manager-web.md). Este documento conserva el resultado histórico de la fase 0.

| Área | Resultado observado | Decisión para ManagerWeb |
| --- | --- | --- |
| `/api4`, `/api4/businesses`, `_links.tabs` | 200. Descubrimiento válido y nombre de empresa Unicode conservado. | Seguir los enlaces de la API v4 y codificar los nombres usados como parámetros. |
| `/openapi/{operación}.json` | 200 para las diez operaciones verificadas. Cada documento expone una ruta de operación. | Generar tipos de las seis operaciones de lectura consumidas por la SPA. |
| `/api4/customer`, POST, PUT y DELETE | El CRUD de clientes funciona en una empresa aislada. El GET posterior al PUT conservó las propiedades originales probadas. | Usar el GET en la primera entrega. El formulario de escritura se abordará después de validar los permisos y tipos de objetos. |
| `/api4/customer-batch` | Paginación predeterminada de 50 objetos y segunda página de 5 con 55 registros. | Reservar v4 batch para consultas que cumplan su contrato de filtrado. |
| `/api2/customers` | Búsqueda del registro 55 desde la primera página, `totalRecords` correcto y campos calculados por el servidor. | Fuente de lectura para las tablas de clientes hasta completar el contrato de v4. |
| `/api4/sales-invoice-view`, `/api2/sales-invoices` | Una factura de dos unidades a 150,25 produjo un total de 300,50 y coincidió en ambas respuestas. La vista en español devolvió textos formateados. | Vista tipada de factura y listado con importes de ManagerServer. |
| Errores HTTP | 400 ante empresa omitida, 404 ante ruta inexistente, 401 sin sesión, 403 para empresa y operación denegadas. | Estados de conexión, error y acceso en Nuxt. |
| Login/logout en Server | Creación inicial de contraseña, cookie de sesión, login del lector y cierre de sesión comprobados. | La aplicación original gestiona las credenciales. El proxy mantiene el origen compartido y la SPA usa la cookie del navegador. |
| Usuario restringido | Solo vio su empresa y sus clientes. POST de cliente, otra empresa y la vista tipada de factura devolvieron 403. El listado legado de facturas denegadas devolvió 401. | Aplicar las restricciones que manifiesta el servidor y utilizar únicamente vistas tipadas para los documentos del piloto. |

## Diferencias reproducidas

| Diferencia | Resultado de la ejecución | Trabajo pendiente antes de ampliar el alcance |
| --- | --- | --- |
| Filtro `Keys` de v4 | Un GUID individual devolvió más registros en `customer-batch`. | Corregir el filtrado de claves antes de adoptar este recurso en búsquedas dirigidas. |
| Filtro de cliente en facturas | La consulta con `PageSize=1` y un cliente cuyo registro estaba fuera de esa página devolvió una página vacía. | Aplicar el filtro antes de la paginación y verificar el total de registros. |
| Bloqueo de períodos | El formulario original rechazó con 400 la factura fechada en enero de 2026 con cierre al 31 de enero. La misma creación por v4 devolvió 200. | Reutilizar las validaciones contables del servidor antes de habilitar escritura desde Nuxt. |
| GUID de un tipo distinto en DELETE | Un DELETE dirigido a clientes con el GUID de una factura eliminó el objeto de prueba. | Comprobar que el GUID pertenece al tipo de entidad en la ruta antes de actualizar o borrar. |
| Permisos en vista genérica | El lector sin permiso para facturas no pudo usar `sales-invoice-view` (403), pero `view-v1` entregó la vista. | Verificar los permisos específicos de la entidad en el despacho genérico de vistas. |
| Crear empresa por usuario restringido | `POST /api4/business` respondió 200 bajo la sesión de un lector. | Igualar la política de alta de empresas con la de la pantalla de administración. |

Estas pruebas se encuentran en [validate-api.mjs](../ManagerWeb/scripts/validate-api.mjs). El frontend inicial utiliza consultas y vistas tipadas. Los formularios y la gestión original siguen disponibles durante la fase de transición.

## Base de frontend implementada

- SPA de Nuxt en `/app/`, con proxy HTTP local de desarrollo, soporte de las redirecciones originales y reenvío de API y recursos de ManagerServer.
- Cliente HTTP centralizado con cancelación, tiempo de espera, errores por estado HTTP y enlaces limitados al origen de la aplicación.
- Tipos OpenAPI generados desde el servidor y contratos TypeScript para los listados de la API v2. Se conserva la representación exacta de los números decimales en las lecturas.
- Selección de empresas, resumen de registros, búsqueda y paginación de clientes y facturas, detalle de clientes y vista de factura. Los indicadores del resumen corresponden a recuentos de registros y moneda configurada.
- Layout responsive de Nuxt UI con modo claro/oscuro, menú lateral, cambio de empresa y acceso al Manager original.

La información mostrada procede de empresas y registros creados en una instancia de prueba real. No se introdujeron datos contables simulados en los componentes Vue.

## Verificación del proyecto

La compilación de ManagerServer terminó correctamente. NuGet señaló vulnerabilidades conocidas en las versiones existentes de `Microsoft.AspNetCore.WebUtilities`, `Microsoft.OpenApi` y `System.Security.Cryptography.Pkcs`. Esas dependencias requieren revisión antes de un despliegue de producción.

Las pruebas en Chromium confirmaron el recorrido empresa → resumen → clientes → búsqueda y detalle de cliente → facturas → vista de factura con el total del backend. La tabla con 28 clientes mostró 25 registros en la primera página y 3 en la segunda. Una búsqueda global desde la segunda página regresó a la primera y encontró un único registro. También se comprobó un viewport móvil de 390 px y el ciclo de login/logout con el Manager original en modo Server a través del proxy. No se observaron errores JavaScript en esos flujos.

Se verificó `npm ci` desde el lockfile, `npm run typecheck` y `npm run generate`. Se sirvió la salida estática bajo `/app/` y se comprobó en Chromium la apertura y recarga de una ruta profunda de factura con datos reales, sin solicitudes externas de recursos.

Las verificaciones de MFA, restricciones bancarias granulares, concurrencia, operaciones multimoneda y otros flujos financieros especializados se abordarán al ampliar el piloto de acuerdo con el plan.

Las instrucciones para ejecutar y verificar la aplicación están en [ManagerWeb/README.md](../ManagerWeb/README.md). El alcance financiero posterior sigue definido en el [plan técnico](plan-frontend-nuxt.md).
