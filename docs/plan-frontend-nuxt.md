# Plan de desarrollo de un frontend propio para Manager

**Objetivo** — Crear `ManagerWeb`, una interfaz web contable con Nuxt 4 y Nuxt UI 4, reutilizando el proceso ASP.NET Core de ManagerServer, sus datos y su motor contable. La aplicación tendrá una identidad visual propia, soporte para varias empresas y una posible distribución de escritorio posterior.

**Base de la revisión** — Código del repositorio en el commit `8556e79`, inspeccionado el 18 de diciembre de 2026. El análisis cubre el registro de rutas, las clases base de la API, la autenticación, los formularios, las vistas financieras y la integración Electron. Los contratos HTTP analizados inicialmente de forma estática se comprobaron durante la fase 0 con .NET 10. Consulta los [resultados de fase 0](fase-0-manager-web.md).

## 1. Decisión de arquitectura

Crear una tercera carpeta `ManagerWeb/` junto a `ManagerDesktop/` y `ManagerServer/`. Desarrollar la versión web primero y mantener Electron como opción de distribución en una fase posterior. `ManagerServer` seguirá siendo la fuente de datos, permisos, historial, movimientos, cálculos financieros y documentos. La nueva interfaz consumirá principalmente `/api4` y aprovechará las rutas actuales para cubrir las funciones que todavía dependen de HTML.

La primera versión será una aplicación SPA (`ssr: false`) servida en `/app/`, con una puerta de entrada HTTP que comparta el mismo origen con ManagerServer. Esto permite utilizar las cookies actuales, acceder a la interfaz histórica durante la migración y evitar dependencias de Node en producción si se publican únicamente los archivos estáticos. [Documentación de despliegue de Nuxt 4](https://nuxt.com/docs/4.x/getting-started/deployment).

```mermaid
flowchart LR
    B[Navegador] --> G[Proxy inverso / mismo origen]
    E[Electron - fase posterior] --> G
    G -->|/app/ y /app/_nuxt/| W[ManagerWeb - Nuxt 4 + Nuxt UI 4]
    W -->|Peticiones HTTP| G
    G -->|API v4, login, archivos y rutas existentes| S[ManagerServer - ASP.NET Core 10]
    S --> C[Motor contable y permisos]
    S --> D[Datos .manager / SQLite e historial]
```

- En desarrollo, ejecutar Nuxt en el puerto 3000 y ManagerServer en el 5000. Configurar un proxy local para las llamadas de API y los flujos históricos. La aplicación Nuxt utilizará rutas relativas para las solicitudes al servidor.
- En producción web, el proxy inverso (por ejemplo Caddy o Nginx) servirá la compilación estática bajo `/app/`, con fallback a la entrada SPA para sus rutas internas. Las rutas restantes seguirán llegando a ManagerServer. Conservar método HTTP, query, cookies, respuestas binarias, `Location` y `HX-Redirect`. Aplicar HTTPS en el acceso remoto.
- Si se necesitan adaptadores de autenticación, composición de datos o transformación de contratos, añadir una capa de integración pequeña en Nitro (`server/api/`) bajo un prefijo propio. Esta variante requerirá ejecutar Node en producción. Evaluar su necesidad después del piloto.
- Para mantener el ejecutable original, la alternativa preferida es el proxy externo. Si se desea incluir la SPA en el servidor en un futuro, el cambio de publicación y enrutamiento de `/app/` puede hacerse en `HttpServer.cs` sin alterar el motor contable.

## 2. Diagnóstico de las aplicaciones actuales

| Área | Implementación encontrada | Implicación para el nuevo frontend |
| --- | --- | --- |
| Desktop | Electron inicia ManagerServer con `--edition=desktop`, en una dirección loopback y un puerto elegido dinámicamente. | Reutilizar el ciclo de vida del proceso y desarrollar la SPA aparte. |
| Ventanas y pestañas | `window-manager.js` utiliza `WebContentsView`. `main.js` y los scripts preload controlan IPC, impresión, zoom, navegación, pestañas y PDF. | La versión de navegador tendrá navegación propia. La distribución Electron conservará las prestaciones del sistema operativo que necesite. |
| Backend | Proyecto único .NET 10, con ASP.NET Core, recursos web embebidos y SQLite. `HttpServer.cs` registra las API y delega el resto de rutas a handlers. | La API y las rutas históricas pueden coexistir con Nuxt. |
| Interfaz existente | C# genera HTML mediante `HttpHandlers/` y `Components/`. Hay Vue, HTMX, Select2, jQuery y estilos Tailwind embebidos. | Crear los componentes Vue de forma independiente, usando los modelos y comportamiento actual como guía funcional. |
| Persistencia | `ApplicationData/Businesses/Businesses.cs` escribe mediante transacciones SQLite, registra cambios por usuario y actualiza la base en memoria. | Todas las escrituras deben seguir pasando por ManagerServer y su mecanismo de persistencia. |
| Contabilidad | `Model/`, `Core/`, `Query/` y los handlers de informes implementan asiento, impuestos, inventario, divisas, cobros y balances. | Los importes definitivos y estados contables provendrán del servidor. |
| Contrato API moderno | `Api/` contiene 1.529 archivos versionados, incluyendo clases CRUD, recursos, vistas e informes. `Endpoints/` descubre las operaciones y genera OpenAPI. | Existe una base amplia para el nuevo cliente. La equivalencia de reglas con los formularios antiguos requiere verificación. |
| Localización | `Globalization/`, `Assets/Translations.json`, `Localizations/` y la configuración `DateAndNumberFormat`. | Ofrecer español e inglés desde el inicio, con fechas, moneda y reglas regionales de cada empresa. Diseñar componentes compatibles con RTL. |

Fuentes del repositorio — [README](../README.md), [proyecto .NET](../ManagerServer/ManagerServer.csproj), [HttpServer](../ManagerServer/HttpServer.cs), [backend-manager.js](../ManagerDesktop/backend-manager.js), [window-manager.js](../ManagerDesktop/window-manager.js), [preload.js](../ManagerDesktop/preload.js), [Businesses.cs](../ManagerServer/ApplicationData/Businesses/Businesses.cs).

## 3. Contrato de integración

### API v4 como interfaz principal

Las rutas se derivan del nombre de la clase C# y del verbo HTTP. Por ejemplo, `GetSalesInvoiceBatch` se publica como `GET /api4/sales-invoice-batch`, mientras `PostSalesInvoice` se publica como `POST /api4/sales-invoice`. La API utiliza JSON camelCase y genera un documento OpenAPI separado por operación bajo `/openapi/{operación}.json`. También registra una interfaz de referencia Scalar.

El cliente debe poder descubrir recursos a través de `_links`, recorrer los enlaces `href` devueltos, interpretar las acciones `_actions` (enlaces a documentos OpenAPI) y utilizar el esquema real de cada operación. Los enlaces pueden incluir `?q=` con datos Protocol Buffers codificados en Base64Url. Se conservarán como URLs opacas. En solicitudes construidas por el cliente se utilizarán los parámetros normales documentados y se verificará su binding en ASP.NET Core.

Fuentes — [Endpoint.cs](../ManagerServer/Endpoints/Endpoint.cs), [HydratedEndpoint.cs](../ManagerServer/Endpoints/HydratedEndpoint.cs), [MapEndpointsExtension.cs](../ManagerServer/Endpoints/MapEndpointsExtension.cs), [Hyperlinks.cs](../ManagerServer/Api/Hyperlinks.cs).

| Operación | Método y ruta | Forma de entrada/salida observada |
| --- | --- | --- |
| Descubrir API | `GET /api4` | `_links.businesses` |
| Empresas visibles | `GET /api4/businesses` | `businesses[]` con nombre y enlace a sus módulos |
| Crear empresa | `POST /api4/business` | `{ "name": "…" }` → booleano. Revisar autorización antes de exponer. |
| Módulos | `GET /api4/tabs?business=…` | `_links` a recursos. La lista actual contiene enlaces que pueden estar restringidos. |
| Listar clientes | `GET /api4/customer-batch?business=…&skip=0&pageSize=50` | `items[]`, cada uno con `key`, `item`, `_links` y `_actions` |
| Obtener cliente | `GET /api4/customer?business=…&key=…` | Objeto del modelo o `null` |
| Crear cliente | `POST /api4/customer` | `{ "business": "…", "value": { … } }` → GUID |
| Editar cliente | `PUT /api4/customer` | `{ "business": "…", "key": "…", "value": { … } }` → booleano |
| Eliminar cliente | `DELETE /api4/customer?business=…&key=…` | Booleano |
| Facturas de venta | `GET /api4/sales-invoice-batch` | Paginación básica de objetos, con filtro opcional por cliente |
| Factura calculada | `GET /api4/sales-invoice-view?business=…&key=…&language=es` | `TransactionView` con datos del documento y sus importes calculados |
| Informes | `GET /api4/reports?business=…` | Directorio de informes y sus enlaces |
| Balance general | `GET /api4/balance-sheet-batch` / `GET /api4/balance-sheet-view` | Configuraciones de informes y ejecución de una configuración por clave |
| Configuración | `GET /api4/settings?business=…` | Directorio de configuración contable |
| Configuración básica de empresa | `GET /api4/business-details`, `/api4/date-and-number-format`, `/api4/lock-date` | Objetos singleton de datos de empresa, formato regional y bloqueo contable |
| Catálogos de factura | `GET /api4/tax-code-batch`, `/api4/foreign-currency-batch`, `/api4/balance-sheet-account-batch`, `/api4/profit-and-loss-statement-account-batch` | Impuestos, divisas y cuentas contables que se seleccionan por GUID |

El contexto de empresa se establece mediante `business` o `Manager-Business`, según `AuthorizedEndpoint`. En POST y PUT forma parte del DTO de la operación. Las claves son GUID, pero el nombre de empresa identifica el negocio en la API y debe codificarse adecuadamente en rutas. Los ejemplos de la tabla se basan en el código y se probarán con el servidor ejecutándose.

Fuentes — [GetDefault](../ManagerServer/Api/GetDefault.cs), [GetBusinesses](../ManagerServer/Api/Businesses/GetBusinesses.cs), [PostBusiness](../ManagerServer/Api/Businesses/PostBusiness.cs), [GetTabs](../ManagerServer/Api/Businesses/Business/GetTabs.cs), [AuthorizedEndpoint](../ManagerServer/Api/Businesses/Business/AuthorizedEndpoint.cs), [GetObjectBatchEndpoint](../ManagerServer/Api/Businesses/Business/GetObjectBatchEndpoint.cs), [PostObjectEndpoint](../ManagerServer/Api/Businesses/Business/PostObjectEndpoint.cs), [PutObjectEndpoint](../ManagerServer/Api/Businesses/Business/PutObjectEndpoint.cs).

### Funcionalidades que pueden necesitar rutas existentes o una ampliación de API

| Función | Situación encontrada | Estrategia inicial |
| --- | --- | --- |
| Autenticación web | `Login`, `LoginPassword`, `CreatePassword`, `LoginSetupMfa`, `Logout` son handlers HTML con cookies y redirecciones. | Integrar el login existente en el mismo origen. Regresar a `/app/` una vez completada la autenticación y el MFA, inicialmente mediante un acceso desde la interfaz existente o una adaptación que respete las redirecciones. Para un login Nuxt completo, definir un contrato JSON sobre los servicios de sesión existentes. |
| Usuario y roles | La administración global de usuarios y el perfil utilizan handlers existentes. | Usar los flujos existentes y validar qué información de usuario/permisos necesita Nuxt. |
| Búsqueda y tablas contables | El v4 de listas devuelve modelos y paginación básica. `/api2` expone resultados de tablas históricas con columnas calculadas, `totalRecords`, búsqueda y ordenación según el handler. | Usar v4 para objetos y evaluar `/api2` como puente de lectura para las tablas ricas. Aislarlo en un adaptador y planificar su sustitución. |
| Resumen financiero | `SummaryView.cs` calcula y genera HTML. No se identificó un endpoint dedicado al resumen dentro de `Api/`. | Empezar con informes tipados ya configurados. Para reproducir el resumen original, exponer los agregados calculados por su misma lógica. |
| Formularios y valores por defecto | `VueForm.cs` y los atributos de modelos contienen inicialización, dependencias, reglas de visibilidad, referencias, cálculos y validaciones. | Implementar formularios específicos por dominio. Reutilizar el formulario histórico para operaciones aún sin equivalente validado. |
| Selectores dependientes | `Autocomplete.cs` ofrece búsqueda JSON, filtros y expansión de entidades. | Adaptador de catálogos y búsquedas, con contratos y permisos comprobados. |
| PDF, impresión, temas y correo | Existen vistas tipadas, `/api4/view`, `/api4/view-v1`, handlers `Pdf` y `SendEmail`, además de integración Electron. | Vista de documento propia con datos oficiales. Mantener el flujo de PDF, impresión, temas y correo existentes hasta validar su reemplazo visual. |
| Archivos y copias | Hay CRUD de metadatos de adjunto, `/upload/start`, `/upload/chunk`, `/upload/complete`, `/upload/abort`, y handlers de preparación, importación y backup. | Reutilizar sus contratos binarios y formularios. Confirmar permisos por empresa y manejo de archivos grandes. |
| Portal cliente y extensiones | `HttpHandlers/CustomerPortal/`, `HttpHandlers/Extensions/` y configuraciones relacionadas. | Mantener disponibles las rutas específicas existentes hasta abordar su migración. |

Ejemplo de puente de lectura a validar en la fase 0 — `GET /api2/sales-invoices?skip=0&pageSize=50&term=123&fields=…`, con cookie de sesión y `Manager-Business` codificado. La respuesta de `NakedObjectsWithJsonOutput` incorpora las columnas que calcula Manager y el total de registros. Usar el catálogo OpenAPI de `/api2` para verificar nombres de campos y opciones. No depender de `/api3` para funciones nuevas, ya que su registro está agrupado como obsoleto.

Fuentes — [Api2.cs](../ManagerServer/HttpHandlers/Api2/Api2.cs), [NakedObjectsWithJsonOutput](../ManagerServer/HttpHandlers/Businesses/Business/NakedObjectsWithJsonOutput.cs), [NakedObjectsWithSimpleSearch](../ManagerServer/HttpHandlers/Businesses/Business/NakedObjectsWithSimpleSearch.cs), [MapApiExtension](../ManagerServer/MapApiExtension.cs), [SummaryView](../ManagerServer/HttpHandlers/Businesses/Business/Summary/SummaryView.cs), [VueForm](../ManagerServer/HttpHandlers/Businesses/Business/VueForm.cs), [Autocomplete](../ManagerServer/HttpHandlers/Businesses/Business/Autocomplete.cs), [ResumableUploadExtension](../ManagerServer/Extensions/ResumableUploadExtension.cs).

## 4. Hallazgos que condicionan las operaciones contables

Estas diferencias están presentes en el código revisado. Son prioridades para el piloto y para activar escrituras y usuarios restringidos.

| Prioridad | Hallazgo | Resolución y criterio de salida |
| --- | --- | --- |
| Crítica | Los endpoints genéricos POST/PUT v4 llaman directamente a `Businesses.Process`. En `VueForm.InnerPost` se aplican antes comprobaciones de fecha de bloqueo, asignación automática de referencias, tipos decimales y tipos de cambio. `FormDelete` y `BatchDelete` comprueban también el período bloqueado. | Ejecutar el conjunto de operaciones de prueba por ambos caminos. Mientras existan diferencias, conservar el formulario actual para mutaciones contables. Si se exponen escrituras v4 de forma nativa, extraer y reutilizar las reglas del servidor y preservar la transacción y el historial existentes. |
| Crítica | `PutObjectEndpoint<T>` y `DeleteObjectEndpoint<T>` reciben un GUID y procesan el cambio sin comprobar explícitamente que la clave corresponda al tipo `T`. | Comprobar claves desconocidas y de otros tipos con un usuario limitado. Rechazar actualizaciones/borrados de tipo incorrecto en el servidor o utilizar el flujo ya validado. |
| Crítica | `GetTabs` y los recursos batch construyen enlaces y acciones de forma general. `AuthorizedEndpoint` comprueba los permisos por namespace y verbo, pero no toda restricción granular queda demostrada. `GetViewV1` reenvía unas solicitudes por reflexión y en una rama llama a `AuthorizedHandle()` del destino, por lo que requiere revisión del permiso específico. | Verificar permisos por empresa, módulo, operación y cuenta bancaria. Utilizar vistas tipadas con controles verificados, y exponer acciones únicamente según permisos comprobados. Verificar que accesos directos, enlaces manipulados y rutas proxy respetan los mismos controles. |
| Alta | `GetObjectBatchEndpoint` llama a `Where` para `Keys` sin asignar el resultado. Además, filtra después de `Skip/Take` y no proporciona total ni orden explícito en su contrato. | Probar colecciones de más de 50 registros. Utilizar el listado histórico adecuado cuando se exija total, búsqueda global y filtros correctos. Una ampliación posterior de v4 debería filtrar antes de paginar, aplicar un orden estable y retornar metadatos de paginación. |
| Alta | `PostBusiness` comprueba autenticación mediante su clase base, mientras que la UI histórica separa funciones de administración. | Validar la política de creación de empresas por perfil y aplicar el mismo control desde la API antes de habilitar esta acción. |
| Alta | La API v4 materializa modelos completos y `PUT` reemplaza el objeto. La respuesta HTTP probada sí incluye `timestamp`; el endpoint de actualización genérico no comprueba ese valor antes de guardar. | Para edición, leer el objeto original, conservar las propiedades no editadas y verificar campos personalizados y datos antiguos. Probar usuarios editando simultáneamente y estudiar un mecanismo de versión si se requiere detección fiable de conflictos. |

Fuentes — [VueForm.cs](../ManagerServer/HttpHandlers/Businesses/Business/VueForm.cs), [FormDelete.cs](../ManagerServer/HttpHandlers/Businesses/Business/FormDelete.cs), [BatchDelete.cs](../ManagerServer/HttpHandlers/Businesses/Business/BatchDelete.cs), [DeleteObjectEndpoint](../ManagerServer/Api/Businesses/Business/DeleteObjectEndpoint.cs), [GetViewV1](../ManagerServer/Api/Businesses/Business/GetViewV1.cs), [GetObjectBatchEndpoint](../ManagerServer/Api/Businesses/Business/GetObjectBatchEndpoint.cs), [Object.cs](../ManagerServer/Model/Object.cs), [UserPermissions.cs](../ManagerServer/Model/UserPermissions.cs).

La modalidad de integración con backend sin modificaciones es viable para el piloto de lectura y el uso progresivo de funciones históricas. Si se requiere reemplazar visualmente todos los formularios, el alcance incluye completar la interfaz HTTP y cubrir estas diferencias en ManagerServer. El motor contable y el formato de almacenamiento pueden seguir siendo los mismos.

## 5. Stack y estructura del proyecto

| Tecnología | Uso |
| --- | --- |
| Nuxt 4 + Vue 3 + TypeScript | SPA, rutas, layouts, composables y tipado |
| `@nuxt/ui` 4 + Tailwind CSS 4 | Sistema visual, componentes, temas y accesibilidad |
| Nuxt `useFetch`/`useAsyncData` y cliente `$fetch` | Lecturas reactivas y ejecución de mutaciones |
| Pinia (`@pinia/nuxt`) | Estado de sesión, empresa activa y preferencias de interfaz |
| `@nuxtjs/i18n` | Locales y traducciones de la nueva interfaz |
| Zod | Validación de contratos seleccionados y formularios |
| `openapi-typescript` | Tipos generados a partir de documentos OpenAPI v4 por operación |
| `decimal.js` | Representación decimal y cálculos preliminares de entrada con precisión controlada |
| Vitest + Playwright | Pruebas unitarias/de contrato y pruebas de flujos completos |

Fijar versiones compatibles de la rama mayor 4 mediante el lockfile. Usar Node 22 o superior según la [documentación de Nuxt](https://nuxt.com/docs/4.x/getting-started/installation). Nuxt UI 4 reúne los componentes de dashboard y app en `@nuxt/ui`, incluida la barra lateral redimensionable y las tablas basadas en TanStack. [Instalación de Nuxt UI](https://ui.nuxt.com/docs/getting-started/installation/nuxt), [Nuxt UI 4](https://ui.nuxt.com/docs/releases/v4.0.0).

Estructura propuesta, siguiendo las convenciones de [Nuxt 4](https://nuxt.com/docs/4.x/directory-structure).

```text
Manager/
├── ManagerDesktop/
├── ManagerServer/
└── ManagerWeb/
    ├── app/
    │   ├── app.vue
    │   ├── app.config.ts
    │   ├── assets/css/main.css
    │   ├── layouts/
    │   │   ├── default.vue
    │   │   ├── auth.vue
    │   │   └── document.vue
    │   ├── pages/
    │   │   ├── index.vue
    │   │   ├── login.vue
    │   │   └── businesses/
    │   │       ├── index.vue
    │   │       └── [business]/
    │   │           ├── index.vue
    │   │           ├── customers/
    │   │           ├── sales-invoices/
    │   │           ├── purchase-invoices/
    │   │           ├── banking/
    │   │           ├── inventory/
    │   │           ├── reports/
    │   │           └── settings/
    │   ├── components/
    │   │   ├── dashboard/
    │   │   ├── accounting/
    │   │   ├── tables/
    │   │   └── forms/
    │   ├── composables/
    │   ├── services/manager/
    │   ├── middleware/
    │   └── stores/
    ├── shared/types/
    │   ├── generated/
    │   └── contracts/
    ├── i18n/locales/
    ├── public/
    ├── scripts/
    ├── tests/
    ├── nuxt.config.ts
    └── package.json
```

Configuración mínima orientativa para la variante estática, previa al ajuste del proxy y la integración de módulos complementarios.

```ts
export default defineNuxtConfig({
  ssr: false,
  app: { baseURL: '/app/' },
  modules: ['@nuxt/ui', '@pinia/nuxt', '@nuxtjs/i18n'],
  css: ['~/assets/css/main.css']
})
```

El CSS base importará `tailwindcss` y `@nuxt/ui`. La aplicación raíz envolverá el layout y las páginas en `UApp`. Preparar fuentes e iconos empaquetados localmente para que las instalaciones de escritorio y red aislada funcionen sin conexiones externas.

### Responsabilidades de la capa cliente

- Un único cliente HTTP recibe rutas locales o enlaces generados por Manager. Gestiona respuestas JSON/HTML/binarias, cancelación, límites de espera, 400/401/403/404/500 y los diferentes contratos heredados. Una misma sesión identifica al usuario en todo el flujo.
- Los servicios por dominio (`businesses`, `customers`, `invoices`, `banking`, `inventory`, `reports`) encapsulan los endpoints y transforman DTOs a datos de presentación cuando sea necesario.
- Guardar en Pinia únicamente estado transversal. Las consultas de registros deben mantenerse asociadas a la empresa y el usuario, se cancelarán e invalidarán al cambiar de empresa, cerrar sesión o completar operaciones relevantes.
- Los tipos OpenAPI se generarán a partir de una instancia de la misma versión de ManagerServer usando una lista de operaciones consumidas. El script guardará los contratos y permitirá detectar cambios incompatibles. `HttpServer.cs` también soporta publicación de OpenAPI, pero la opción actual `--openapi-output-dir` escribe únicamente `view-v1.json`, por lo que habrá que descargar las demás operaciones mediante HTTP.
- Los formularios utilizarán esquemas por dominio, componentes reutilizables para dinero, fechas, cuentas y líneas. La validación visual complementará la validación del servidor. Para los campos dinámicos se reutilizarán pequeños renderizadores y se conservará el sentido de los atributos originales (condiciones, selección dependiente, campos personalizados y valores iniciales).
- Para los importes definitivos, utilizar datos calculados por las vistas e informes del backend. Validar precisión decimal en la entrada y serialización, enums y fechas de calendario sin desplazamientos por zona horaria. En vistas formateadas, conservar los textos monetarios y las fechas que el servidor genera.

## 6. Diseño de experiencia de usuario

Estética de aplicación contable profesional con tipografía legible, superficie neutra, acento índigo o azul petróleo, estados con color y texto, cifras tabulares y densidad ajustable. Diseño adaptable a escritorio, tablet y móvil, incluyendo modo oscuro y navegación por teclado.

| Pantalla | Diseño propuesto con Nuxt UI |
| --- | --- |
| Selector de empresa | Lista buscable, tarjetas con nombre, acceso reciente y acciones condicionadas a permisos. `UInput`, `UCard`, `UDropdownMenu`. |
| Área de trabajo | Sidebar plegable y redimensionable (`UDashboardGroup`, `UDashboardSidebar`, `UNavigationMenu`), empresa activa, navegación jerárquica, panel principal y accesos rápidos (`UDashboardSearch`). |
| Inicio financiero | Indicadores de ingresos, gastos, liquidez, saldos pendientes y gráficos por período/división cuando los datos oficiales estén disponibles. Enlace desde cada cifra al informe correspondiente. |
| Clientes y documentos | `UTable` con búsqueda, paginación, selección, columnas configurables, filtros visibles, badges de estado y panel de detalle. Ordenar y filtrar la colección completa cuando el servidor lo permita. |
| Facturas, recibos, pagos y asientos | Formularios organizados por secciones (`UForm`, `UFormField`, `UInputMenu`, `USelectMenu`, `UCalendar`), tabla de líneas editable, totales visibles, acciones de guardado y confirmación ante cambios pendientes. |
| Documentos e informes | Layout centrado para impresión, tablas jerárquicas, cabeceras agrupadas, cifras alineadas, expansión de cuentas y drill-down. Acciones de exportación, PDF y correo. |
| Configuración | Menú por familias de configuración, formularios breves y explicación contextual de efectos contables. |
| Estados y accesibilidad | `USkeleton`, `UAlert`, toasts, foco correcto al abrir un diálogo, estados vacíos con una acción de resolución y mensajes de error localizados. |

Los filtros, tamaños de tabla y columnas pueden guardarse como preferencias por usuario y empresa. La navegación agrupará las funciones en Inicio, Ventas, Compras, Tesorería, Inventario, Contabilidad, Nómina, Informes y Configuración. Utilizar módulos visibles y permisos verificados para personalizar el menú. [DashboardSidebar](https://ui.nuxt.com/docs/components/dashboard-sidebar), [Table](https://ui.nuxt.com/docs/components/table).

## 7. Alcance y prioridad de módulos

| Prioridad | Módulo | Entregable y dependencias |
| --- | --- | --- |
| P0 | Plataforma | Navegación, sesión, selección de empresa, permisos, localización, cliente API, manejo de fallos y retorno a funciones existentes. |
| P0 | Clientes y proveedores | Listas, detalle, creación y edición verificadas, búsqueda por nombre/código, campos personalizados. |
| P0 | Ventas | Facturas, detalle calculado, cobros pendientes, cancelación/abonos, referencias automáticas y documento imprimible. Depende de clientes, cuentas, impuestos y monedas. |
| P0 | Finanzas e informes básicos | Plan contable, impuestos, divisas, balance general, resultados y libro mayor; dashboard alimentado por resultados oficiales. |
| P1 | Compras | Facturas de compra, pagos pendientes, proveedores y notas de débito. |
| P1 | Bancos y caja | Recibos, pagos, cuentas, transferencias, estado de conciliación y flujos de importación bancaria. |
| P1 | Inventario | Artículos, servicios, existencias, almacenes, costes, movimientos y documentos de entrega. |
| P1 | Contabilidad | Asientos, saldos iniciales, períodos bloqueados, divisiones, proyectos, informes fiscales y configuración avanzada. |
| P2 | Procesos ampliados | Órdenes y cotizaciones, transacciones recurrentes, activos fijos/intangibles, producción, nómina, inversiones, capital, gastos y tiempo facturable. |
| P2 | Administración completa | Usuarios, roles, importación y restauración, copias, historia, archivos adjuntos, plantillas, extensiones, portal cliente, informes personalizados y distribución Electron. |

P0 es la primera entrega operativa: la navegación y los informes existentes podrán utilizarse desde Nuxt antes de activar los formularios propios validados. P1 completa el ciclo diario de contabilidad. P2 busca la paridad con los módulos habilitados de ManagerServer. Los módulos de prioridad inferior seguirán accesibles mediante la interfaz histórica durante la transición.

## 8. Plan de ejecución

Estimación inicial para un desarrollador dedicado, expresada en semanas-persona y sujeta a verificar el alcance de los formularios y las diferencias de API. El tiempo de pruebas con responsables contables puede modificar el calendario.

| Fase | Duración orientativa | Trabajo | Criterio de finalización |
| --- | --- | --- | --- |
| 0. Prueba de integración | 1–2 semanas | Instalar .NET 10, ejecutar ManagerServer con datos de prueba aislados, obtener OpenAPI, inventariar endpoints por pantalla, verificar auth, permisos, listas, escritura y cálculos. | Matriz de contratos y pruebas de paridad reproducibles. Decidir los flujos que usan v4, una ruta existente o una ampliación puntual del backend. |
| 1. Base Nuxt | 1–2 semanas | Crear `ManagerWeb`, dependencias, proxy, sistema visual, tipos, sesión, selección multiempresa, navegación y componentes base. | Inicio de sesión correcto, cambio de empresa y listado con datos reales del servidor en escritorio y móvil. |
| 2. Clientes y catálogos | 1–2 semanas | Clientes, proveedores, impuestos, monedas, cuentas y selectores. | Al menos un flujo CRUD completo validado con roles y preservación de campos. |
| 3. Ventas y documentos | 2–3 semanas | Facturas, líneas, referencias, divisa, impuestos, notas de crédito, vista e impresión. | El documento y sus movimientos coinciden con Manager y se respetan los períodos bloqueados. |
| 4. Informes y dashboard | 1–3 semanas | Balances, resultados, libro mayor, indicadores y detalle por cuenta. | Comparación de resultados con la interfaz existente para períodos, divisas y bases contables de prueba. |
| 5. Ciclo diario | 3–6 semanas | Compras, tesorería, conciliación, inventario y diario, incluida la configuración que requieran. | Ciclo de compra/venta, cobro/pago y conciliación completo con pruebas de paridad. |
| 6. Paridad ampliada y desktop | Varias iteraciones | Módulos especializados, administración, exportaciones, archivos, extensiones, portal y empaquetado Electron. | Cada módulo pasa la matriz de paridad y los flujos históricos necesarios tienen sustituto validado. |

El MVP de las fases 0–4 representa aproximadamente **6–12 semanas-persona**, suponiendo que las rutas existentes puedan cubrir temporalmente las operaciones sin API equivalente. La previsión de paridad completa se obtendrá con la matriz de alcance de fase 0.

La primera tarea implementable será un recorrido vertical con una empresa de prueba — autenticación, consulta de empresas, selección, listado de clientes, apertura de una factura real y comparación de los importes de la vista con el sistema actual. Después se añadirá el flujo de creación/edición de clientes con sus pruebas de autorización e integridad antes de migrar los formularios transaccionales.

### Comprobaciones iniciales de fase 0

Desde la raíz del repositorio, con el SDK de .NET 10 instalado, iniciar una instancia temporal de escritorio con un directorio de datos dedicado.

```bash
manager_test_data=$(mktemp -d)
dotnet run --project ManagerServer/ManagerServer.csproj -- \
  --urls http://127.0.0.1:5100 \
  --edition=desktop --path "$manager_test_data"
```

En otra terminal, comprobar los recursos y los esquemas de las primeras operaciones, antes de construir el cliente.

```bash
curl -fsS http://127.0.0.1:5100/api4
curl -fsS http://127.0.0.1:5100/api4/businesses
curl -fsS http://127.0.0.1:5100/openapi/get-customer-batch.json
curl -fsS http://127.0.0.1:5100/openapi/post-customer.json
curl -fsS http://127.0.0.1:5100/openapi/get-sales-invoice-view.json
```

Crear o restaurar una empresa de prueba en esa instancia. Repetir las comprobaciones contra otra instancia en modo Server, con un directorio aislado y cuentas de prueba para cada rol. Registrar método, ruta, parámetros, DTO, resultado esperado, resultado observado, permisos y diferencias de comportamiento para cada flujo. Esta matriz determinará qué módulos se pueden habilitar de forma nativa en Nuxt desde la primera entrega.

## 9. Integración futura con ManagerDesktop

La aplicación Electron actual empaqueta el ejecutable ManagerServer como recurso, mantiene sus ventanas y pestañas y abre la raíz del servidor local. Para incorporar Nuxt se propone:

1. Generar `ManagerWeb/.output/public` con `nuxt generate` y empaquetar su contenido como recurso en electron-builder.
2. Reutilizar `backend-manager.js` para arrancar ManagerServer con su puerto y `--edition=desktop`, conservar el directorio de datos configurado en `config-manager.js` y esperar hasta tener una respuesta HTTP válida.
3. Utilizar una puerta de entrada local que sirva la SPA y reenvíe las rutas del backend en el mismo puerto visible para Chromium. La variante alternativa consiste en que ManagerServer sirva los recursos Nuxt mediante una integración de archivos estáticos. Ambas opciones necesitan fallback de rutas `/app/`.
4. Cambiar las URLs de inicio y navegación de `main.js`, `window-manager.js` y `menu-builder.js` a `/app/`, adaptando la detección de URLs internas en `window-utils.js` y `tab-utils.js`. Mantener la raíz histórica como acceso de compatibilidad.
5. Adaptar el puente `electronAPI` a impresión, PDF y zoom. Validar el origen y la entrada de las operaciones IPC y las rutas de navegación, manteniendo `contextIsolation: true` y `nodeIntegration: false`.
6. Probar instaladores Windows, macOS y Linux, descarga de archivos, impresión, múltiples ventanas, rutas profundas y funcionamiento completo sin acceso a Internet.

En modo desktop el backend resuelve automáticamente el usuario local con permisos completos. La puerta de entrada y el proceso de ManagerServer deben quedar limitados a loopback, con comprobación de host/origen y sin acceso desde otras máquinas. La edición Server conservará su autenticación multiusuario.

Fuentes — [package.json](../ManagerDesktop/package.json), [backend-manager.js](../ManagerDesktop/backend-manager.js), [main.js](../ManagerDesktop/main.js), [window-manager.js](../ManagerDesktop/window-manager.js), [window-utils.js](../ManagerDesktop/window-utils.js), [tab-utils.js](../ManagerDesktop/tab-utils.js), [UserResolutionMiddleware](../ManagerServer/Authentication/UserResolutionMiddleware.cs).

## 10. Seguridad de la integración y criterios de aceptación

- **Sesiones** — Reutilizar la cookie `session` HttpOnly y el mecanismo de MFA de ManagerServer. Validar redirecciones de login, cierre, expiración y cambio de contraseña. En remoto, aplicar HTTPS y configuración de cookie Secure cuando corresponda. Las credenciales y claves de acceso se gestionarán en servidor. Los endpoints v4 también admiten Basic mediante `UserResolutionMiddleware`, útil para pruebas de contrato controladas.
- **Autorización** — Probar administrador, usuario restringido a una empresa, usuario de solo lectura y usuario con cuentas bancarias limitadas. El cliente debe mostrar las acciones permitidas y el servidor rechazar accesos indebidos aunque se modifique directamente una solicitud. Verificar protección de mutaciones ante CSRF, origen y exposición del proxy, incluidas las rutas históricas.
- **Documentos** — Usar datos calculados por Manager; tratar pies HTML, temas personalizados, URLs e imágenes como contenido dinámico. Renderizar contenido HTML personalizado en un contexto adecuadamente aislado o saneado. Revisar enlaces de drill-down hacia las rutas existentes.
- **Integridad** — Probar fecha de bloqueo, GUID de otro objeto, duplicación/reintento tras pérdida de respuesta, referencias, multimoneda, impuestos incluidos, descuentos, campos personalizados y edición concurrente. Evitar reintentos automáticos de mutaciones sin una clave de idempotencia soportada. Verificar que el historial registra al usuario real.
- **Resultados contables** — Ejecutar operaciones con los mismos datos por la interfaz original y la nueva. Comparar registros, asientos, saldo de cliente, balance, resultados, impuestos, inventario, cuentas por cobrar/pagar y PDF en los escenarios relevantes. Incluir base caja/devengo, divisiones, decimales y divisas.
- **Datos existentes** — Trabajar con una copia independiente de prueba mediante `--path`, incluyendo una empresa creada en una versión anterior. Verificar lectura, modificación, exportación de backup y restauración. Probar que los registros hechos desde Nuxt aparecen en la interfaz actual y viceversa.
- **Usabilidad** — Flujos completos en Playwright con teclado y distintos tamaños de pantalla. Comprobar focus visible, nombres accesibles, densidad, contraste, modo oscuro y formatos regionales. Probar listados con 50, 1.000 y 10.000 registros para detectar errores de paginación y cargas excesivas.
- **Publicación** — CI de frontend con typecheck, lint, pruebas y build, seguida de smoke tests contra la versión exacta de ManagerServer. Comparar contratos OpenAPI entre actualizaciones. Mantener el acceso histórico en el mismo origen como alternativa operativa durante el despliegue gradual.

El alcance de esta propuesta asume uso propio o interno. La licencia incluida en el repositorio es FSL-1.1-Apache-2.0 y restringe usos comerciales competidores. Antes de plantear una distribución comercial, revisar las condiciones aplicables a esa versión y sus avisos de terceros. La identidad del nuevo frontend utilizará marca y recursos visuales propios. [LICENSE.md](../LICENSE.md), [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md).
