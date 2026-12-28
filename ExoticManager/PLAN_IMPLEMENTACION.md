# ExoticManager — Plan de implementación

Fecha de elaboración, 19 de diciembre de 2026. Destino del proyecto, `Manager/ExoticManager/`.

Estado al 22 de diciembre de 2026. Las fases 0 a 4 y el alcance funcional de las fases 6 a 9 están implementados. Se dispone de las aplicaciones de negocio previstas, incluyendo el ciclo comercial, tesorería, inventario, producción, activos, nómina, servicios, administración, portales, recurrencias, campos personalizados y guía de primer acceso. La fase 5 incorpora un ETL de origen nativo, idempotente y transaccional, con verificaciones por documento, cuenta, tercero, inventario, submayor y período. Se ha conciliado la migración de casos sintéticos de cada módulo compatible en PostgreSQL.

La calificación técnica y sus evidencias se registran en los informes de verificación de cada fase y el [informe de verificación final](VERIFICACION_FINAL.md). La aceptación productiva y el cierre completo de las fases 5, 6, 7 y 8 requieren un respaldo autorizado de la empresa real, comprobar sus variantes de datos, conciliar sus cortes y aprobar sus pruebas de aceptación de negocio.

Sistema contable y de gestión multiempresa para uso interno, con backend Django, frontend React y migración de las empresas existentes en ManagerServer.

## 1. Objetivo y decisiones de arquitectura

Desarrollar ExoticManager como un monolito modular Django con base de datos relacional propia, API REST versionada y una interfaz web integrada. Cada entrada funcional del menú tendrá una app Django responsable de sus modelos, migraciones, permisos, casos de uso y API. La contabilidad de partida doble y las reglas financieras compartidas residirán en un núcleo contable común.

La primera entrega operativa cubrirá empresas, usuarios, clientes, proveedores, cuentas, impuestos, monedas, órdenes de compra, facturas de venta y compra, recibos, pagos, asientos e informes financieros básicos. Las entregas sucesivas incorporarán los demás módulos de ManagerServer hasta alcanzar la paridad funcional acordada.

| Decisión | Diseño |
| --- | --- |
| Backend | Django 6.x, Django REST Framework (DRF) y ORM nativo. |
| Frontend | React 19 y TypeScript estricto, empaquetados por Vite e integrados mediante `django-vite`. |
| Estilos e iconos | Tailwind CSS v4 con `@tailwindcss/vite`, e iconos `@gravity-ui/icons`. Identidad visual propia de ExoticManager. |
| Persistencia | PostgreSQL 17 y `psycopg` 3, una base por entorno, tablas relacionales y transacciones atómicas explícitas. |
| Multiempresa | Esquema compartido, aislamiento por `business_id`, permisos por membresía y módulo. |
| Protocolo de ejecución | ASGI, interpretando el requisito `aWSGI` como ASGI debido al requisito de Django Channels. Daphne como servidor inicial. |
| Tiempo real | Django Channels con `channels-redis` para comunicación entre instancias. |
| Integraciones | Webhooks salientes persistentes, con firma HMAC, reintentos e idempotencia. |
| Contratos | Claves JSON, incluidos objetos anidados, siempre en `snake_case`. API propia `/api/v1/`. |
| Administración | Django Admin activo y usuario personalizado desde la primera migración. |
| Tipado | Python 3.13 como runtime inicial, compatibilidad mínima con 3.12, `mypy`, `django-stubs` y TypeScript `strict`. |
| Arquitectura de software | SOLID, servicios de aplicación por caso de uso, dependencias explícitas y eventos de dominio. |
| Entornos | `config/settings/base.py`, `local.py`, `staging.py`, `prod.py` y `test.py`. |

Django 6.1.4 es la versión estable publicada al momento de redactar el plan y DRF declara compatibilidad con la serie 6.1. Channels 4.3.2 declara soporte hasta Django 6.0 en su metadata publicada, por lo que la fase inicial verificará Django 6.1 con las dependencias reales. Se utilizará Django 6.0.11 como base compatible si esa prueba falla, con actualización a 6.1 o 6.2 LTS dentro de su ventana de soporte. PostgreSQL 17 satisface el mínimo de PostgreSQL 15 de Django 6.1. Se fijarán las versiones exactas tras resolver los lockfiles y superar las pruebas de integración. [Django](https://www.djangoproject.com/download/), [DRF](https://www.django-rest-framework.org/), [Channels](https://pypi.org/project/channels/), [PostgreSQL y Django](https://docs.djangoproject.com/en/6.1/ref/databases/).

Se propone Python 3.13 y Node.js 24 LTS, con las últimas actualizaciones de seguridad disponibles de esas series. La fase 0 comprobará la matriz real de Python, Django, DRF, Channels, `django-vite`, React, Vite y los paquetes de tipado. [Requisitos de Vite](https://vite.dev/guide/), [Versiones de Node.js](https://nodejs.org/en/about/previous-releases).

## 2. Inventario de referencia de ManagerServer

La revisión del repositorio parte del commit `8556e79` y de las correcciones locales documentadas en el proyecto. Los elementos que condicionan el diseño son los siguientes.

| Evidencia del repositorio | Implicación para ExoticManager |
| --- | --- |
| [`Helpers/TabsExtensions.cs`](../ManagerServer/Helpers/TabsExtensions.cs) y [`Model/Tabs.cs`](../ManagerServer/Model/Tabs.cs) definen 40 pestañas de negocio, su visibilidad y dependencias. | Crear una app por pestaña y habilitación configurable por empresa. |
| [`Api/Businesses/Business/GetTabs.cs`](../ManagerServer/Api/Businesses/Business/GetTabs.cs) y [`Api/BusinessObjectsResource.cs`](../ManagerServer/Api/BusinessObjectsResource.cs) exponen enlaces y colecciones con convenciones de nombres mixtas. | Definir recursos DRF explícitos, sin depender de los DTO heredados. |
| [`ApplicationData/ApplicationData.Types.cs`](../ManagerServer/ApplicationData/ApplicationData.Types.cs) y [`ApplicationData/Serialization.cs`](../ManagerServer/ApplicationData/Serialization.cs) describen objetos, cambios y contenido binario Protobuf de SQLite. | Extraer mediante un conversor compatible con la versión de Manager y cargar modelos PostgreSQL normalizados. |
| [`Core/GeneralLedgerTransactions.cs`](../ManagerServer/Core/GeneralLedgerTransactions.cs) y [`Query/GeneralLedger/GeneralLedgerTransaction.cs`](../ManagerServer/Query/GeneralLedger/GeneralLedgerTransaction.cs) implementan cálculo y agregación del libro mayor. | Establecer un único motor de contabilización y conciliación de resultados. |
| [`Model/PurchaseOrder.cs`](../ManagerServer/Model/PurchaseOrder.cs) distingue una orden de compra de una transacción del libro mayor. | Separar compromisos de compra, cantidades recibidas, facturación y efectos contables. |
| [`Core/AccountingPeriodValidation.cs`](../ManagerServer/Core/AccountingPeriodValidation.cs) controla modificaciones que afectan períodos cerrados y cambios en tasas de cambio y costos. | Controlar el cierre desde los servicios y aplicar la regla a todas las entradas de escritura. |
| [Fase 0](../docs/fase-0-manager-web.md) y [fase 1](../docs/fase-1-manager-web.md) registran regresiones de permisos, filtros, GUID, cierres y concurrencia, y 67 comprobaciones históricas posteriores a las correcciones. | Incorporar esos escenarios como regresiones de la API nueva y verificar lotes atómicos. |

El alcance se apoyará en este inventario funcional y en resultados contables comparables, con interfaz original de ExoticManager. El repositorio de referencia contiene una licencia FSL-1.1-Apache-2.0 que identifica el uso interno como propósito permitido. [Licencia incluida en el repositorio](../LICENSE.md).

## 3. Arquitectura del sistema

```mermaid
flowchart TD
    U[Usuario / integración] --> P[Proxy inverso HTTPS]
    P -->|HTTP| A[Daphne / Django ASGI]
    P -->|WebSocket| C[Django Channels]
    P -->|Estáticos| S[Assets React / Vite]
    A --> UI[Shell Django y Admin]
    A --> API[DRF / API v1]
    API --> APP[Apps y servicios de dominio]
    UI --> APP
    APP --> L[Motor contable]
    APP --> DB[(PostgreSQL)]
    L --> DB
    APP -->|Misma transacción| O[Outbox en PostgreSQL]
    O --> W[Worker de eventos y webhooks]
    W -->|HTTPS firmado| H[Integraciones internas]
    W --> R[(Redis / channel layer)]
    R --> C
    C --> U
```

- Django sirve el HTML de arranque, las sesiones, la API, el administrador y las rutas de descarga autorizadas. React se monta dentro de esa plantilla y comparte origen con la API.
- Los servicios de aplicación coordinan permisos, validaciones, persistencia, contabilización, auditoría y eventos dentro de límites transaccionales definidos.
- Los consumidores WebSocket se ejecutan bajo ASGI. Los servicios contables permanecerán síncronos para poder usar `transaction.atomic()` y, cuando se invoquen desde async, se adaptará el caso de uso completo con `database_sync_to_async`. Django documenta la limitación de las transacciones en modo asíncrono. [Django async](https://docs.djangoproject.com/en/6.1/topics/async/).
- PostgreSQL mantiene los datos, el historial, las secuencias y los eventos durables. Redis proporciona comunicación entre procesos, y los clientes recuperan datos canónicos mediante REST cuando pierden o reciben una notificación.
- Los webhooks y otras tareas fiables se ejecutan en un proceso de trabajo independiente, usando la base de datos como registro transaccional de entregas.

## 4. Estructura de `ExoticManager/`

```text
ExoticManager/
├── manage.py
├── pyproject.toml
├── uv.lock
├── .python-version
├── .env.example
├── .gitignore
├── config/
│   ├── __init__.py
│   ├── asgi.py
│   ├── urls.py
│   ├── routing.py
│   └── settings/
│       ├── __init__.py
│       ├── base.py
│       ├── local.py
│       ├── staging.py
│       ├── prod.py
│       └── test.py
├── apps/
│   ├── __init__.py
│   ├── common/
│   ├── users/
│   ├── businesses/
│   ├── business_settings/
│   ├── ledger/
│   ├── customers/
│   ├── suppliers/
│   ├── purchase_orders/
│   ├── purchase_invoices/
│   ├── sales_invoices/
│   ├── payments/
│   ├── receipts/
│   ├── journal_entries/
│   ├── reports/
│   ├── summary/
│   ├── integrations/
│   ├── legacy_import/
│   └── ... (resto de apps de la sección 5)
├── templates/
│   └── app_shell.html
├── frontend/
│   ├── package.json
│   ├── package-lock.json
│   ├── vite.config.ts
│   ├── tsconfig.json
│   └── src/
│       ├── main.tsx
│       ├── app/
│       ├── features/
│       │   ├── customers/
│       │   ├── purchase_orders/
│       │   ├── sales_invoices/
│       │   └── ...
│       └── shared/
│           ├── api/
│           ├── components/
│           ├── hooks/
│           ├── types/
│           └── styles/
├── static_build/                   # salida generada por Vite
├── tests/
│   ├── integration/
│   ├── contracts/
│   ├── migrations/
│   └── financial_parity/
├── scripts/
│   └── legacy_export/              # extractor auxiliar versionado
├── infra/
│   ├── Dockerfile
│   ├── compose.yaml
│   └── nginx.conf
└── PLAN_IMPLEMENTACION.md
```

Cada app funcional tendrá su `AppConfig` con nombre completo, por ejemplo `apps.purchase_orders`, sus modelos y directorio `migrations/` propios. Una estructura apropiada para una app financiera es la siguiente.

```text
apps/purchase_orders/
├── __init__.py
├── apps.py
├── models.py
├── migrations/
│   └── __init__.py
├── admin.py
├── services.py
├── selectors.py
├── validators.py
├── events.py
├── api/
│   ├── serializers.py
│   ├── views.py
│   ├── permissions.py
│   └── urls.py
└── tests/
```

La estructura se ampliará cuando la complejidad del módulo lo justifique. Los selectores centralizan lecturas relevantes y los servicios las operaciones de negocio. Las vistas DRF y los formularios del administrador delegan a esos servicios.

## 5. Módulos de negocio y modelos propios

**P0** corresponde al primer sistema operativo, **P1** completa el ciclo contable y **P2** amplía la paridad. Las 40 pestañas de ManagerServer están representadas a continuación con una app por entrada. Los grupos visuales del menú serán encabezados de navegación.

| Menú | App en `apps/` | Modelos principales propuestos | Prioridad |
| --- | --- | --- | --- |
| Resumen | `summary` | `DashboardPreference`, `DashboardWidget` | P0 |
| Bancos y caja | `bank_and_cash_accounts` | `BankAccount`, `BankStatementLine` | P0 |
| Recibos | `receipts` | `Receipt`, `ReceiptLine`, `ReceiptAllocation` | P0 |
| Pagos | `payments` | `Payment`, `PaymentLine`, `PaymentAllocation` | P0 |
| Transferencias entre cuentas | `inter_account_transfers` | `InterAccountTransfer` | P1 |
| Conciliaciones bancarias | `bank_reconciliations` | `BankReconciliation`, `ReconciliationLine` | P1 |
| Reclamaciones de gastos | `expense_claims` | `ExpenseClaim`, `ExpenseClaimLine` | P2 |
| Clientes | `customers` | `Customer`, `CustomerContact` | P0 |
| Cotizaciones de venta | `sales_quotes` | `SalesQuote`, `SalesQuoteLine` | P1 |
| Órdenes de venta | `sales_orders` | `SalesOrder`, `SalesOrderLine` | P1 |
| Facturas de venta | `sales_invoices` | `SalesInvoice`, `SalesInvoiceLine` | P0 |
| Notas de crédito | `credit_notes` | `CreditNote`, `CreditNoteLine` | P1 |
| Recargos por mora | `late_payment_fees` | `LatePaymentFee` | P2 |
| Notas de entrega | `delivery_notes` | `DeliveryNote`, `DeliveryNoteLine` | P1 |
| Tiempo facturable | `billable_time` | `BillableTimeEntry` | P2 |
| Recibos de retención | `withholding_tax_receipts` | `WithholdingTaxReceipt` | P2 |
| Proveedores | `suppliers` | `Supplier`, `SupplierContact` | P0 |
| Cotizaciones de compra | `purchase_quotes` | `PurchaseQuote`, `PurchaseQuoteLine` | P1 |
| Órdenes de compra | `purchase_orders` | `PurchaseOrder`, `PurchaseOrderLine` | P0 |
| Facturas de compra | `purchase_invoices` | `PurchaseInvoice`, `PurchaseInvoiceLine` | P0 |
| Notas de débito | `debit_notes` | `DebitNote`, `DebitNoteLine` | P1 |
| Recepciones de mercancía | `goods_receipts` | `GoodsReceipt`, `GoodsReceiptLine` | P1 |
| Artículos de inventario | `inventory_items` | `InventoryItem`, `StockMovement`, `StockCostLayer` | P1 |
| Transferencias de inventario | `inventory_transfers` | `InventoryTransfer`, `InventoryTransferLine` | P1 |
| Bajas de inventario | `inventory_write_offs` | `InventoryWriteOff`, `InventoryWriteOffLine` | P1 |
| Órdenes de producción | `production_orders` | `ProductionOrder`, `ProductionOrderLine` | P2 |
| Proyectos | `projects` | `Project`, `ProjectBudget` | P1 |
| Empleados | `employees` | `Employee` | P2 |
| Nómina | `payslips` | `Payslip`, `PayslipLine` | P2 |
| Inversiones | `investments` | `Investment`, `InvestmentValuation` | P2 |
| Activos fijos | `fixed_assets` | `FixedAsset`, `AssetComponent` | P2 |
| Depreciaciones | `depreciation_entries` | `DepreciationEntry`, `DepreciationLine` | P2 |
| Activos intangibles | `intangible_assets` | `IntangibleAsset` | P2 |
| Amortizaciones | `amortization_entries` | `AmortizationEntry`, `AmortizationLine` | P2 |
| Cuentas de capital | `capital_accounts` | `CapitalAccount`, `CapitalSubaccount` | P2 |
| Cuentas especiales | `special_accounts` | `SpecialAccount` | P2 |
| Asientos contables | `journal_entries` | `JournalEntry`, `JournalEntryLine` | P0 |
| Carpetas | `folders` | `Folder`, `FolderMembership` | P2 |
| Informes | `reports` | `SavedReport`, `ReportDefinition`, `ReportPreference` | P0 |
| Configuración | `business_settings` | `BusinessSettings`, `DocumentDefaults` | P0 |

Las apps siguientes cubren el menú de plataforma, las acciones de empresa y los catálogos utilizados por el resto del sistema.

| Función | App | Modelos principales | Prioridad |
| --- | --- | --- | --- |
| Empresas | `businesses` | `Business`, `BusinessMembership`, `BusinessModule` | P0 |
| Acceso y usuarios | `users` | `User`, `Role`, `RolePermission`, `ServiceCredential` | P0 |
| Perfil | `profiles` | `UserPreference` | P0 |
| Plan de cuentas y libro mayor | `ledger` | `Account`, `AccountGroup`, `AccountingPeriod`, `AccountingSource`, `Posting`, `PostingLine`, `DocumentSequence` | P0 |
| Impuestos | `taxes` | `TaxCode`, `TaxRate`, `TaxComponent` | P0 |
| Monedas | `currencies` | `Currency`, `BusinessCurrency`, `ExchangeRate` | P0 |
| Divisiones | `divisions` | `Division` | P0 |
| Artículos y servicios no inventariables | `non_inventory_items` | `NonInventoryItem` | P0 |
| Campos personalizados | `custom_fields` | `CustomFieldDefinition`, `CustomFieldValue` | P0/P1 |
| Archivos adjuntos | `attachments` | `Attachment`, `StoredFile` | P0 almacenamiento e importación, P1 interfaz completa |
| Historial | `audit` | `AuditEntry` | P0 |
| Integraciones y webhooks | `integrations` | `DomainEvent`, `WebhookSubscription`, `WebhookDelivery`, `WebhookAttempt` | P0 |
| Copias y restauración | `backups` | `BackupJob`, `RestoreJob` | P1 |
| Correo | `emails` | `EmailTemplate`, `EmailMessage`, `EmailDelivery` | P0 importación de historial, P1 envío e interfaz |
| Reglas de bancos | `bank_rules` | `BankRule` | P1 |
| Saldos iniciales | `opening_balances` | `OpeningBalanceImport`, `OpeningBalanceLine` | P0 |
| Almacenes | `inventory_locations` | `InventoryLocation` | P1 |
| Kits de inventario | `inventory_kits` | `InventoryKit`, `InventoryKitComponent` | P2 |
| Recurrencias | `recurring_transactions` | `RecurringSchedule`, `RecurringOccurrence` | P2 |
| Preferencias de documentos y plantillas | `document_templates` | `DocumentTemplate`, `DocumentFooter` | P1/P2 |
| Portal de clientes | `customer_portals` | `CustomerPortal`, `PortalAccessGrant` | P2 |
| Extensiones | `extensions` | `ExtensionRegistration`, `ExtensionConfiguration` | P2 |
| Soporte interno | `support` | `SupportRequest` | P2 |
| Migración desde Manager | `legacy_import` | `ImportRun`, `LegacyObjectMap`, `ImportCheckpoint`, `ImportIssue` | P0 |

`common` contendrá bases abstractas, tipos, errores, contratos generales y utilidades sin modelos de dominio propios. Los demás elementos de configuración e informes se resolverán como pantallas internas de su app propietaria. Si en el futuro se presenta una pantalla como nueva entrada funcional independiente del menú, se le asignará su correspondiente app y migraciones.

Se mantendrá un registro de cada módulo, sus dependencias, las rutas y sus permisos. Las funcionalidades instaladas estarán disponibles para todas las empresas que las activen y tengan los permisos correspondientes. El estado de una función y el historial existente se tendrán en cuenta antes de desactivarla. Los tests verificarán que cada entrada del menú corresponde a una `AppConfig` instalada.

## 6. PostgreSQL y consistencia contable

### 6.1. Modelo relacional

```mermaid
erDiagram
    BUSINESS ||--o{ BUSINESS_MEMBERSHIP : grants
    USER ||--o{ BUSINESS_MEMBERSHIP : joins
    BUSINESS ||--o{ CUSTOMER : owns
    BUSINESS ||--o{ SUPPLIER : owns
    BUSINESS ||--o{ ACCOUNT : owns
    SUPPLIER ||--o{ PURCHASE_ORDER : receives
    PURCHASE_ORDER ||--|{ PURCHASE_ORDER_LINE : contains
    SUPPLIER ||--o{ PURCHASE_INVOICE : issues
    PURCHASE_ORDER_LINE ||--o{ PURCHASE_INVOICE_LINE : references
    PURCHASE_INVOICE ||--|{ PURCHASE_INVOICE_LINE : contains
    CUSTOMER ||--o{ SALES_INVOICE : receives
    SALES_INVOICE ||--|{ SALES_INVOICE_LINE : contains
    PAYMENT ||--o{ PAYMENT_ALLOCATION : allocates
    PURCHASE_INVOICE ||--o{ PAYMENT_ALLOCATION : settled_by
    RECEIPT ||--o{ RECEIPT_ALLOCATION : allocates
    SALES_INVOICE ||--o{ RECEIPT_ALLOCATION : settled_by
    BUSINESS ||--o{ ACCOUNTING_SOURCE : owns
    ACCOUNTING_SOURCE ||--o{ POSTING : records
    POSTING ||--|{ POSTING_LINE : balances
    ACCOUNT ||--o{ POSTING_LINE : receives
    BUSINESS ||--o{ DOMAIN_EVENT : emits
    DOMAIN_EVENT ||--o{ WEBHOOK_DELIVERY : schedules
```

Cada entidad de negocio tendrá un UUID, `business_id`, fechas de creación y modificación y, cuando sea mutable, un `version` entero. Las líneas serán tablas propias, con orden determinista e integridad referencial hacia sus cabeceras. Los documentos contabilizables se vincularán mediante una FK tipada a `AccountingSource`, que identifica de forma única la empresa, clase y UUID del documento de origen. Las contabilizaciones y sus reversos podrán referenciarse sin depender de una relación genérica sin integridad de base de datos.

- `Decimal` en Python y `DecimalField`/`numeric` en PostgreSQL. Como puntos de partida, importes `(24, 8)`, cantidades y precios `(24, 10)`, tasas `(24, 12)`, con precisión definitiva validada contra los datos de origen. Los importes en moneda base se redondearán según la moneda, y toda pérdida de precisión en importación se registrará y resolverá.
- Fechas contables como `DateField`, timestamps técnicos como `DateTimeField` en UTC y preferencias de zona horaria por empresa. Los importes y tipos de cambio históricos conservarán su precisión y fecha efectiva.
- `UniqueConstraint` para códigos y secuencias que deban ser únicos por empresa, `CheckConstraint` para invariantes de fila, relaciones protegidas para documentos y cuentas referenciados e índices compuestos para `business_id`, fecha, estado y búsqueda.
- Las relaciones entre entidades pertenecientes a empresas utilizarán verificación en el servicio y restricciones compuestas en PostgreSQL sobre `(business_id, id)` cuando sean necesarias. Se crearán mediante migraciones de la app propietaria, con dependencias explícitas y comprobación de restricciones en CI.
- Las relaciones entre apps tendrán FK declaradas por etiqueta, dependencias de migración acíclicas y referencias al modelo de usuario configurable. Las consultas y uniones de entidades se limitarán a la empresa autorizada.

### 6.2. Invariantes del libro mayor

1. La cuenta, empresa, moneda, fecha efectiva e importe de cada línea contable estarán definidos y se validarán antes de confirmar la contabilización.
2. Cada contabilización efectiva tendrá al menos dos líneas y deberá cumplir `sum(debit_base) == sum(credit_base)` a la precisión de la moneda base. Cada línea tendrá importe no negativo y un solo lado positivo. Un constraint trigger diferible de PostgreSQL comprobará el balance y la cantidad de líneas al confirmar, además de la validación del servicio.
3. Los documentos contabilizados tendrán historial inmutable de movimientos. Su corrección utilizará reversos y nuevos movimientos trazables. Los borradores podrán editarse o eliminarse según los permisos y sus dependencias.
4. Los estados de cobro y pago se derivarán de las asignaciones autorizadas y del saldo pendiente, incluyendo adelantos, créditos y pagos parciales según las reglas aprobadas.
5. Las órdenes de compra registrarán compromisos y cantidades pendientes de recibir o facturar. La contabilización de cuentas por pagar surgirá de las facturas, y los movimientos de inventario seguirán el evento de recepción/entrega definido por la política contable del módulo.
6. Los cierres impedirán crear, modificar, revertir o ajustar movimientos efectivos en las fechas bloqueadas. La modificación de tasas, costos y configuraciones financieras deberá comprobar también sus efectos históricos.
7. Los informes consultarán los movimientos contabilizados como fuente única e incluirán trazabilidad al documento de origen. Las proyecciones, cachés y vistas materializadas podrán regenerarse a partir de esa fuente.

### 6.3. Atomicidad y concurrencia

Cada caso de uso de escritura tendrá un límite explícito `transaction.atomic()`. Dentro de la misma transacción PostgreSQL se guardarán el documento, sus líneas y asignaciones, los movimientos contables, el registro de auditoría y los eventos durables que correspondan. Las llamadas HTTP externas y la actualización WebSocket se procesarán tras el commit.

Se utilizarán `select_for_update()` y orden determinista de bloqueo para secuencias, cierres, saldos y asignaciones concurrentes. Las mutaciones que afecten un período bloquearán también la fila de período o política de cierre que coordina las escrituras. El control optimista a nivel del documento mediante `version` y `If-Match` evitará sobreescribir ediciones simultáneas. Los conflictos de asignación y los deadlocks se tratarán con errores de dominio y reintentos acotados, únicamente cuando el comando sea seguro de repetir. Los lotes declarados atómicos harán rollback completo ante cualquier registro inválido.

Se mantendrá `ATOMIC_REQUESTS=False` y autocommit para lecturas. Las pruebas de bloqueo y rollback se ejecutarán contra PostgreSQL real y utilizarán transacciones independientes. [Transacciones Django](https://docs.djangoproject.com/en/6.1/topics/db/transactions/).

## 7. API REST y contrato JSON obligatorio

### 7.1. Recursos y autenticación

DRF expondrá recursos versionados por empresa con routers explícitos. Los endpoints seguirán estas convenciones.

| Método y ruta | Resultado |
| --- | --- |
| `GET /api/v1/businesses/` | Empresas autorizadas para el usuario. |
| `GET /api/v1/businesses/{business_id}/modules/` | Módulos activos y permisos efectivos para construir el menú. |
| `GET /api/v1/businesses/{business_id}/customers/` | Clientes con búsqueda, filtros, orden y paginación. |
| `POST /api/v1/businesses/{business_id}/customers/` | Crear un cliente. |
| `GET/PATCH/PUT /api/v1/businesses/{business_id}/purchase_orders/{id}/` | Consultar o modificar una orden de compra. |
| `POST .../purchase_orders/{id}/cancel/` | Cancelar una orden de forma auditable. |
| `POST .../sales_invoices/{id}/post/` | Confirmar y contabilizar una factura. |
| `POST .../sales_invoices/{id}/reverse/` | Registrar la reversión autorizada. |
| `POST .../receipts/` y `POST .../payments/` | Registrar cobros y pagos. |
| `GET .../reports/trial_balance/` | Balance de comprobación para un período. |
| `GET .../reports/balance_sheet/` | Balance general por fecha. |
| `GET .../reports/profit_and_loss/` | Estado de resultados por período. |
| `POST .../integrations/webhook_subscriptions/` | Registrar una suscripción autorizada. |

El navegador utilizará sesión Django con cookie `HttpOnly`, CSRF y solicitudes de mutación bajo el mismo origen. Las integraciones recibirán credenciales de servicio independientes, revocables, con alcance de empresa y permisos de API. Los filtros siempre se aplicarán antes de paginar. Las consultas de lista, detalle, exportación y acciones por lote estarán sujetas al mismo control de acceso.

Se establecerán respuestas 201 para creación, 204 para eliminación válida de borradores, 400 para validación, 401/403 según el mecanismo de autenticación y permisos de DRF, 404 para recursos fuera del ámbito autorizado y 409/412 para conflictos de negocio o concurrencia. Las credenciales de servicio y las mutaciones tendrán límites de uso y claves de idempotencia asociadas a empresa, actor, operación y hash del cuerpo. Una repetición con el mismo contenido devolverá el resultado previamente confirmado.

### Búsqueda directa de identificadores

La API y la interfaz ofrecerán búsquedas de coincidencia exacta, sensibles a mayúsculas, espacios y acentos, con igualdad sobre el campo almacenado y sin aproximaciones ni prefijos. La correspondencia de los identificadores originales de Manager es la siguiente.

| Entidad | Campo Manager | Campo ExoticManager | Filtro REST |
| --- | --- | --- | --- |
| Clientes y proveedores | `Code` | `code` | `?code=C-001` |
| Productos inventariables | `ItemCode` | `item_code` | `?item_code=INV-001` |
| Productos y servicios no inventariables | `Code` | `code` | `?code=S-001` |
| Órdenes de compra y venta | `Reference` | `reference` | `?reference=PO-001` |
| Facturas de compra y venta | `Reference` | `reference` | `?reference=FV-001` |

`GET /api/v1/businesses/{business_id}/search/?q=INV-001` buscará el mismo valor en todos los módulos habilitados y autorizados. También aceptará exactamente uno de `code`, `item_code` o `reference` para delimitar el campo. Cada resultado incluirá `id`, `resource`, `matched_field`, `matched_value` y `label`. Si varios registros comparten el identificador se devolverán todas las coincidencias con paginación. Las entradas vacías, los parámetros repetidos y las claves heredadas en PascalCase/CamelCase serán rechazados.

Cada app propietaria dispondrá de un índice PostgreSQL sobre `(business_id, identificador)`. Se aplicarán los permisos de empresa y módulo antes de la consulta y la paginación. Las pruebas cubrirán coincidencia exacta, ausencia de coincidencias por prefijo o diferencias de mayúsculas, duplicados legítimos, búsqueda entre módulos y aislamiento entre empresas. La fase 1 incluirá los modelos de referencia y sus consultas para activar esta función. Las líneas, movimientos e invariantes financieras de órdenes y facturas se incorporarán cuando se desarrollen sus módulos correspondientes.

### 7.2. `snake_case` en todas las claves JSON

La convención será estricta tanto en las solicitudes como en las respuestas de ExoticManager, incluso en listas anidadas, metadata, cuerpos de errores, filtros estructurados, eventos, webhooks, valores JSONB de dominio, exportaciones y mensajes WebSocket. Las claves deben cumplir `^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$`. `PascalCase`, `camelCase`, prefijos de metadatos y claves arbitrarias se rechazarán con HTTP 400 cuando aparezcan en una entrada JSON.

La política se aplicará en las siguientes capas.

- Serializers DRF con nombres externos explícitos y rechazo de campos inesperados, incluidos serializers anidados. Los modelos y DTO Python seguirán nombres `snake_case` para sus campos.
- Un parser JSON estricto con inspección recursiva de objetos, rechazo de claves duplicadas y valores JSON inválidos. Los errores usarán claves fijas y podrán identificar el campo rechazado en un valor de texto.
- Un renderer y un manejador central de excepciones que validen la forma de las respuestas JSON, con respuesta de error de esquema fijo en caso de incumplimiento interno. Los endpoints ajenos a DRF que produzcan JSON, incluidos los de administrador que se habiliten, usarán validación equivalente o sus pruebas de contrato correspondientes.
- Los campos definidos por usuarios se transmitirán como listas de pares `field_id`/`value`. Sus etiquetas, UUID o nombres arbitrarios serán valores de datos. El tipado y los validadores de JSONB respetarán también esta política.
- OpenAPI se generará como artefacto **YAML** mediante `drf-spectacular`, con generación de tipos TypeScript en CI. Se evita publicar la variante JSON del documento OpenAPI, cuyos campos estructurales pertenecen a un estándar con otras convenciones. Los esquemas de payload de la API respetarán `snake_case`.
- El conversor de la migración convertirá los nombres de Manager al contrato nuevo antes de generar el conjunto de datos intermedio. Las cargas migratorias usarán exclusivamente el formato canónico nuevo.

Ejemplo de creación de una orden de compra.

```json
{
  "supplier_id": "3c0d243e-483d-4d43-81d2-bc199fc710e6",
  "order_date": "2026-12-19",
  "currency_code": "USD",
  "amounts_include_tax": false,
  "lines": [
    {
      "item_id": "16a8b068-0b73-4ffd-a02c-1658bf719f43",
      "description": "Material de empaque",
      "quantity": "2.0000",
      "unit_price": "150.25",
      "tax_code_id": null
    }
  ]
}
```

Ejemplo de respuesta paginada y error de validación de un campo.

```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": "14feb024-b61d-49b9-b742-7ed37fb26982",
      "reference": "PO-0001",
      "status": "draft",
      "total_amount": "300.50",
      "version": 1
    }
  ]
}
```

```json
{
  "error_code": "validation_error",
  "message": "La solicitud contiene campos inválidos.",
  "errors": [
    {"field": "lines[0].quantity", "code": "invalid_quantity"}
  ]
}
```

Los valores monetarios se transmitirán como cadenas decimales para preservar la precisión hasta el navegador. Las fechas ISO 8601, UUID y enums documentados permitirán generar clientes tipados desde los esquemas REST. Un validador recursivo en CI verificará respuestas exitosas y de error, así como los mensajes emitidos por las integraciones.

## 8. SOLID y tipado

| Principio | Aplicación |
| --- | --- |
| S — Single responsibility | Cada app domina una funcionalidad. Los serializers validan representación, los servicios ejecutan operaciones, los selectores consultan y el núcleo contable genera movimientos. |
| O — Open/closed | Nuevos tipos de documento implementarán un contrato de contabilización con sus reglas propias y se registrarán en el módulo correspondiente. |
| L — Liskov substitution | Las políticas de impuestos, contabilización y servicios intercambiables mantendrán invariantes y contratos probados. |
| I — Interface segregation | `Protocol` pequeños para publicación de eventos, cálculo de impuestos, almacenamiento o numeración solo donde exista variación real. |
| D — Dependency inversion | Los casos de uso dependerán de contratos de los servicios compartidos. Adaptadores DRF, Channels, almacenamiento y HTTP suministrarán infraestructura concreta. |

Convenciones de desarrollo en Python.

- Anotaciones completas en APIs públicas, servicios y selectores. Usar `Decimal`, `UUID`, `date`, `datetime`, `Enum`/`TextChoices`, `TypedDict`, `Protocol` y dataclasses inmutables cuando corresponda.
- DTO de entrada y resultado tipados para casos de uso importantes. El código financiero recibe datos validados y devuelve entidades o resultados explícitos.
- `mypy` y `django-stubs` como validadores de tipos, incluyendo mypy para servicios y querysets. `ruff` realiza lint y formato. Cualquier excepción de tipado deberá ser localizada y justificada.
- Reutilizar el ORM y los mecanismos de Django para persistencia, autenticación, administración y migraciones. Usar señales del framework cuando corresponda a eventos de infraestructura. La creación de movimientos, auditoría y webhooks de negocio se orquesta explícitamente en el servicio.
- Evitar consultas N+1 mediante `select_related`, `prefetch_related` y querysets especializados. Cada app posee sus propios datos e invariantes.

## 9. Webhooks y actualizaciones en tiempo real

### 9.1. Eventos de negocio

Los eventos salientes se originan en cambios confirmados por los servicios. El contrato inicial abarca los siguientes agregados.

| Agregado | Tipos de evento (`event_type`) |
| --- | --- |
| Orden de compra | `purchase_order_created`, `purchase_order_updated`, `purchase_order_status_changed`, `purchase_order_cancelled`, `purchase_order_deleted` |
| Factura de venta | `sales_invoice_created`, `sales_invoice_updated`, `sales_invoice_posted`, `sales_invoice_reversed`, `sales_invoice_deleted` |
| Factura de compra | `purchase_invoice_created`, `purchase_invoice_updated`, `purchase_invoice_posted`, `purchase_invoice_reversed`, `purchase_invoice_deleted` |
| Pago | `payment_created`, `payment_updated`, `payment_posted`, `payment_reversed`, `payment_deleted` |
| Recibo | `receipt_created`, `receipt_updated`, `receipt_posted`, `receipt_reversed`, `receipt_deleted` |
| Cliente | `customer_created`, `customer_updated`, `customer_archived`, `customer_deleted` |

Si cambia el saldo o estado derivado de una factura por un recibo, pago o reversión, se incrementará su versión bajo bloqueo dentro de la misma transacción y se registrará adicionalmente su evento `sales_invoice_balance_changed` o `purchase_invoice_balance_changed`. Se emitirá el evento semántico correspondiente a cada transición real y únicamente una vez por cambio confirmado y versión del agregado. Los eliminados de documentos se limitan a registros borrador cuando corresponda.

Formato de evento versionado.

```json
{
  "event_id": "019bd6f0-7c60-75dc-83a1-9249ef71ddba",
  "event_type": "purchase_order_updated",
  "schema_version": 1,
  "occurred_at": "2026-12-19T15:00:00Z",
  "business_id": "e4d67ab1-e7bf-40eb-a4b1-d3c49a44bb8f",
  "aggregate_id": "14feb024-b61d-49b9-b742-7ed37fb26982",
  "aggregate_version": 2,
  "data": {
    "reference": "PO-0001",
    "status": "approved",
    "total_amount": "300.50",
    "currency_code": "USD"
  }
}
```

### 9.2. Patrón transactional outbox

```mermaid
sequenceDiagram
    participant R as DRF / Admin
    participant S as Servicio de dominio
    participant P as PostgreSQL
    participant W as Worker
    participant H as Receptor HTTP
    R->>S: Comando autorizado
    S->>P: BEGIN, bloqueo y validación
    S->>P: Documento, libro mayor, auditoría y eventos
    S->>P: COMMIT
    S-->>R: Resultado confirmado
    W->>P: Reclamar entregas pendientes con lease
    W->>H: POST firmado con event_id
    H-->>W: HTTP 2xx o error
    W->>P: Guardar resultado o programar reintento
```

- Persistir `DomainEvent` y las entregas de las suscripciones habilitadas para ese evento dentro de la transacción de negocio. Una restricción única por `(event_id, subscription_id)` evita duplicar entregas lógicas.
- Un comando de gestión continuo, `dispatch_events`, reclama lotes por `select_for_update(skip_locked=True)` con un lease que permite recuperar trabajos abandonados. La llamada HTTP sucede después de cerrar la transacción de reclamación. La actualización de resultado comprueba el lease vigente.
- `transaction.on_commit()` podrá despertar al worker como optimización. El polling durable recuperará eventos confirmados aunque el proceso falle inmediatamente después del commit.
- Entrega **al menos una vez** con firma HMAC-SHA256 sobre timestamp y bytes exactos del cuerpo, identificadores estables, tiempo de espera, backoff exponencial con jitter y límite de intentos. Las entregas rechazadas permanentemente quedarán visibles para revisión y reenvío.
- El consumidor debe deduplicar por `event_id`. `aggregate_version` permite identificar mensajes llegados fuera de orden. Se documentarán el procedimiento de validación de firma, ventana contra replay, política de reintentos y rotación de secretos.
- Solo administradores de la empresa podrán crear suscripciones autorizadas. Se validarán destinos HTTPS y se aplicará una política de salida de red controlada para integraciones internas, con prevención de SSRF, redirecciones no aprobadas y acceso a servicios sensibles. Secretos cifrados, logs sin credenciales ni datos innecesarios.
- La UI de integraciones mostrará estado, intentos, métricas y capacidad de reenvío autorizado. Los imports y restauraciones tendrán un modo de mantenimiento que registra su auditoría y suprime entregas históricas.

### 9.3. Django Channels

Configurar `config/asgi.py` con `ProtocolTypeRouter`, `get_asgi_application()`, `AuthMiddlewareStack` y validación de origen. Los consumidores atenderán `ws/businesses/{business_id}/events/`. El usuario se autenticará con la sesión Django y se verificará su membresía y permisos de módulos al conectar.

La capa Redis (`channels_redis`) distribuirá avisos de invalidación a grupos autorizados por empresa y módulo. Las notificaciones contendrán únicamente los identificadores y versiones que el usuario esté autorizado a conocer. Las restricciones a nivel de objeto se comprobarán antes de enviar cualquier identificador sensible. Se gestionará revocación de permisos, caducidad de sesión, reconexión y resincronización desde REST. Los eventos durables permanecen en PostgreSQL y permiten reejecución del worker. Channels entrega la actualización en vivo. [Despliegue de Channels](https://channels.readthedocs.io/en/stable/deploying.html), [Channel layers](https://channels.readthedocs.io/en/stable/topics/channel_layers.html).

## 10. Frontend React y experiencia de usuario

Django renderizará `app_shell.html`, React Router gestionará las rutas internas y Vite empaquetará React, TypeScript y los estilos Tailwind v4. Se utilizará TanStack Query para datos del servidor, React Hook Form para formularios y una biblioteca de validación de esquemas como Zod donde aporte valor. El estado de pantalla, filtros y preferencias se distinguirá del estado financiero que reside en PostgreSQL.

### Integración técnica

- Contendrá una entrada `frontend/src/main.tsx`, configuración Vite con `@vitejs/plugin-react` y `@tailwindcss/vite`, y CSS con `@import "tailwindcss"`. Las fuentes Tailwind incluirán los componentes React y las plantillas Django que utilicen sus clases.
- `django_vite` estará en `INSTALLED_APPS`. La plantilla usará `{% load django_vite %}`, `{% vite_hmr_client %}`, `{% vite_react_refresh %}` y `{% vite_asset 'src/main.tsx' %}` según la configuración del entorno.
- Vite generará assets con hash y `manifest.json` mediante `build.manifest`. La ruta de salida y `base` se alinearán con `DJANGO_VITE` y el prefijo `/static/vite/`. El manifiesto apuntará a archivos realmente servidos por el proxy luego de `collectstatic`, conservando los nombres emitidos por Vite. En producción se servirá el build resultante dentro de la misma versión desplegada de Django.
- La ruta SPA manejará rutas profundas de React, dejando `/admin/`, `/api/`, `/ws/` y `/static/` para sus componentes correspondientes. El servidor Vite se usará en `local` con HMR, y staging/prod cargarán exclusivamente el build.
- Las funciones React hablarán con el cliente REST tipado común. Las claves de caché incluirán usuario y empresa. Se cancelarán consultas y limpiarán los datos al cambiar de empresa o cerrar la sesión. Los WebSockets invalidarán las consultas relevantes.
- `@gravity-ui/icons` se importará por componente SVG React y se aplicarán tamaños, colores y etiquetas accesibles desde la UI propia. [django-vite](https://github.com/MrBin99/django-vite), [Tailwind v4](https://tailwindcss.com/docs/installation/using-vite), [Gravity UI Icons](https://github.com/gravity-ui/icons).

### Diseño visual

| Área | Experiencia prevista |
| --- | --- |
| Navegación | Sidebar plegable por grupos funcionales, búsqueda de módulos, selector de empresa y usuario, rutas de contexto y acciones frecuentes. |
| Resumen | Liquidez, ingresos y gastos, cuentas por cobrar/pagar, vencimientos y evolución por período consultados a la API financiera. Acceso al detalle de cada indicador. |
| Clientes y proveedores | Tabla buscable, filtros persistentes, contactos, saldo, historial y documentos relacionados. |
| Documentos | Formularios con cabecera, líneas editables, selectores de artículo y cuenta, impuestos y resumen de importes. Los totales definitivos proceden del backend. |
| Compra y venta | Flujos para pasar de cotización a orden, facturar y vincular recepciones o entregas, con pendientes de cantidades y de saldo visibles. |
| Tesorería | Vistas de caja y banco, asignación de pagos/recibos, conciliación y búsqueda de transacciones con filtros por período. |
| Informes | Tablas contables con cifras alineadas, navegación al asiento, comparación por período, exportación e impresión. |
| Estados y accesibilidad | Estado de carga, error, ausencia de registros y cambios pendientes. Soporte móvil, teclado, foco, color acompañado de etiquetas, modo claro/oscuro e idioma configurable. |

Se propone una identidad sobria con superficies neutras, acento verde petróleo, tipografía Inter, jerarquía clara y números tabulares. Se verificará contraste WCAG 2.2 AA, densidad de tablas, diseño responsive y accesibilidad por teclado en los flujos del MVP.

## 11. Configuración por scope, administración e infraestructura

### 11.1. Settings

| Scope | Configuración |
| --- | --- |
| `base` | Apps y middleware comunes, DRF, autenticación, i18n, timezone, rutas, logging estructurado, validación de configuración y contratos. |
| `local` | `DEBUG=True`, Vite HMR, PostgreSQL y Redis locales de Compose, correo de consola y credenciales de desarrollo. |
| `staging` | `DEBUG=False`, mismo build y servicios que producción, HTTPS, base de datos propia y destinos de webhook de pruebas. |
| `prod` | `DEBUG=False`, hosts explícitos, HTTPS, cookies seguras, secretos de entorno, monitoreo, backups y almacenamiento privado. |
| `test` | PostgreSQL/Redis de pruebas aislados, credenciales efímeras y servicios externos simulados. |

El proceso seleccionará el scope mediante `DJANGO_SETTINGS_MODULE=config.settings.<scope>`. Staging y prod exigirán definición explícita y validarán `SECRET_KEY`, credenciales, hosts, orígenes y conexiones al iniciar. `AUTH_USER_MODEL = "users.User"` se fijará antes de ejecutar la primera migración. Se habilitará el administrador bajo `/admin/`, incluida gestión operativa de empresas, usuarios, registros importados, auditoría, webhooks y estados de procesos.

Los datos de negocio en Django Admin estarán restringidos por empresa y por permisos. Para documentos contabilizables, el administrador mostrará sus datos y ofrecerá acciones específicas que invocan los mismos casos de uso que DRF. Las ediciones directas se reservarán para modelos y campos que puedan modificarse sin incumplir invariantes.

### 11.2. Ejecución y despliegue

- Entorno local con Docker Compose para PostgreSQL y Redis, Daphne para Django, Vite para desarrollo y un proceso `dispatch_events`. `uv` y npm gestionarán dependencias mediante lockfiles reproducibles.
- Staging y prod ejecutarán la misma imagen Django/ASGI y un proxy Nginx para TLS y archivos estáticos. Se permitirán upgrades WebSocket y límites de tamaño, timeout y carga adecuados para operaciones HTTP y realtime.
- PostgreSQL y Redis estarán en una red privada. Las credenciales de aplicación y de migraciones se separarán. El runtime se ejecutará con permisos mínimos. El pool de conexiones se dimensionará según la concurrencia y los límites del servidor, siguiendo las recomendaciones de Django para ASGI.
- CI ejecutará lint, typecheck, pruebas, validación de migraciones, OpenAPI, build frontend y controles de dependencias. El despliegue correrá `migrate` en un único proceso y realizará `collectstatic` con los artefactos de Vite antes de habilitar instancias nuevas.
- Las migraciones de esquema utilizarán cambios aditivos, backfills y retirada de columnas en una entrega posterior cuando corresponda. Se ensayará el despliegue con datos representativos en staging.
- Backups PostgreSQL con `pg_dump` para copias lógicas, respaldo continuo/PITR cuando se requiera, pruebas de restauración y copia coherente de archivos adjuntos. Establecer RPO/RTO mediante medición. Los objetivos iniciales sujetos a validación para producción interna son un RPO ≤ 15 minutos y un RTO ≤ 4 horas.
- Métricas y logs estructurados para latencias de API, errores, conexiones PostgreSQL, tareas pendientes, antigüedad del outbox, fallos de webhooks y salud de Redis. Endpoints de actividad y disponibilidad distinguirán el proceso HTTP de la preparación de sus dependencias.

### 11.3. Seguridad funcional

Permisos por rol, módulo, empresa y operación con acciones de ver, crear, editar, contabilizar, revertir, exportar y administrar. Las operaciones financieras estarán sujetas además a las restricciones de cuenta o división si existen en el origen. Los controles se aplicarán en API, servicios, administración, exportaciones, adjuntos y WebSockets. Las pruebas incluirán accesos cruzados entre empresas, escalamiento de privilegios y permisos restrictivos.

El almacenamiento de adjuntos será privado, siempre con autorización de descarga, comprobaciones de tamaño y SHA-256 y nombres seguros. Se protegerán la sesión, CSRF, secretos, logs, datos sensibles, cuentas privilegiadas y MFA de acuerdo con el mecanismo de autenticación configurado. Los accesos de servicio tendrán rotación y revocación.

## 12. Migración de las empresas del Manager actual a PostgreSQL

### 12.1. Diagnóstico del origen

El archivo `Businesses/<empresa>.manager` es una base SQLite del Manager actual. En la versión del repositorio examinada, `Objects` almacena claves GUID, GUID de tipo, contenido Protobuf y un timestamp de origen. `Changes` guarda los registros agrupados por commit, incluyendo actor, instante, tipos y contenido anterior/posterior. También existen tablas `Emails`, `Images`, `Blobs` y un almacenamiento de adjuntos referenciados por SHA-256 fuera de la base. Las cuentas globales de usuario se almacenan por separado en `Users/<username>` y los permisos de empresa están definidos en los objetos de negocio. [Tipos de persistencia](../ManagerServer/ApplicationData/ApplicationData.Types.cs), [Carga de empresas](../ManagerServer/ApplicationData/Businesses/Businesses.cs), [Serialización](../ManagerServer/ApplicationData/Serialization.cs), [Registro de usuario](../ManagerServer/ApplicationData/Users/UserRecord.cs), [Backup](../ManagerServer/HttpHandlers/Businesses/Business/Backup.cs).

En la carpeta `ManagerServer/ApplicationData/Businesses` del checkout revisado no hay archivos `.manager` de empresas reales. Los volúmenes, tipos de registros utilizados, versión exacta de producción, cobertura del historial y tiempos de migración se medirán durante la fase 0 con una copia autorizada de datos reales.

### 12.2. Diseño ETL y fuentes

```mermaid
flowchart LR
    M[Manager actual] -->|Backup coherente| S[Snapshot SQLite + archivos]
    M -->|API v4 y reportes| V[Referencia de verificación]
    S --> E[Extractor compatible con Manager / Protobuf]
    E --> N[Dataset normalizado versionado snake_case]
    N --> T[(Staging importación)]
    T --> L[Importador Django por app]
    L --> P[(PostgreSQL)]
    P --> R[Reconciliación financiera y de datos]
    V --> R
    R --> G[Aprobación y corte por empresa]
```

1. **Snapshot consistente.** Inventariar empresas, versión Manager, ruta de datos y almacenamiento. Tomar respaldos completos desde una ventana controlada sin escritores concurrentes, con SQLite y adjuntos coherentes entre sí. Incluir exportación de usuarios, imágenes, historial y correo. Verificar los contenidos reales de los respaldos `.manager` o `.manager.tar`. Conservar SHA-256, fecha UTC, versión y tamaño en un manifiesto, y ensayar la restauración en una instancia aislada.
2. **Extracción.** Crear un extractor CLI auxiliar en `scripts/legacy_export/` que use la versión correspondiente del lector Protobuf y el catálogo GUID de tipos de Manager. Puede implementarse inicialmente en .NET con las clases de serialización existentes y ejecutar las actualizaciones de formato de Manager sobre una copia de trabajo. El backend permanente de ExoticManager será Python. El extractor debe incluir todos los objetos y prototipos, tipos históricos, cambios, imágenes, correos y adjuntos. Los tipos desconocidos se registrarán junto con sus datos binarios en el archivo de evidencia. Recoger de la API v4 y los informes las vistas calculadas, haciendo paginación completa con permisos de lectura apropiados.
3. **Transformación.** Generar NDJSON o JSON canónico con claves `snake_case`, registros por empresa y tipo, GUID, relaciones resueltas y representaciones financieras exactas. Cada exportación tendrá `schema_version`, hashes de registro, contadores por tipo y manifiesto de relaciones. Validar con esquemas tipados y mantener un mapeo explícito de los campos por versión del origen. Los blobs y archivos se almacenarán aparte por hash.
4. **Staging y carga.** Aplicar migraciones Django al esquema, cargar primero un área de staging de la app `legacy_import`, validar el dataset y transferirlo a las tablas del dominio en orden de dependencias con transacciones por agregado o lote. Los servicios de importación reconstruirán movimientos históricos bajo un contexto de migración controlado, auditado y aislado. Los cierres importados se activarán después de validar todos los movimientos históricos y las tasas.
5. **Validación.** Reconciliar conteos, identificadores, relaciones, adjuntos y resultados contables contra un snapshot de Manager, con acta de diferencias por empresa y fecha de corte.

La secuencia de carga será empresas y usuarios, configuración y catálogos, cabeceras y líneas de documentos, relaciones y asignaciones (segunda pasada para dependencias cruzadas), movimientos contables y de inventario, historial, correo y adjuntos. El importador comprobará las referencias pendientes antes de cerrar cada empresa. Los saldos e indicadores se calcularán a partir de los movimientos resultantes.

El extractor conservará la estructura original y documentará cuál campo de origen se transforma en cuál campo nuevo. Se utilizará `Decimal` en Python y parsing decimal exacto en todo el flujo. Los ticks .NET originales se conservarán como `legacy_timestamp_ticks` (`bigint`), además del timestamp UTC convertido, porque PostgreSQL representa timestamps con precisión de microsegundos.

### 12.3. Mapeo de datos

| Origen | Destino | Regla de transformación |
| --- | --- | --- |
| Archivo y detalles de empresa | `businesses.Business`, `business_settings.BusinessSettings` | Registrar identificador estable de origen y moneda, datos legales, formatos, divisiones y preferencias. |
| `Objects.Key` y `ContentType` | `LegacyObjectMap` y entidades de cada app | Mantener GUID legado, tipo y empresa. Reutilizar GUID como PK cuando sea válido y globalmente único. Ante colisión entre empresas, reservar UUID nuevo determinista y resolver todas las FK mediante el mapa. |
| `Customer`, `Supplier` | `customers`, `suppliers` | Identificación, direcciones, contactos, moneda, cuentas de control, condiciones y estado inactivo. |
| Plan contable y configuración | `ledger`, `taxes`, `currencies`, `divisions` | Mapear grupos, cuentas de balance y resultados, impuestos simples/múltiples, retenciones, tasas y posiciones históricas. |
| `PurchaseOrder`, `SalesOrder`, cotizaciones | Apps de órdenes y cotizaciones | Conservar referencia, líneas, fechas, precios, impuestos, descuentos, cancelaciones y vínculos a documentos relacionados. |
| `SalesInvoice`, `PurchaseInvoice` | Apps de facturas | Cabecera, líneas, vencimiento, moneda, importe, retenciones, referencia a orden, estado y contabilización histórica. |
| `Receipt`, `Payment`, notas de crédito/débito | Apps correspondientes | Importes, fechas, asignaciones a facturas, adelantos, cuentas bancarias y transacciones vinculadas. |
| Documentos de inventario y costos | `inventory_items` y apps de movimientos | Existencias por artículo/ubicación, movimientos, cantidades, costos unitarios y política de valorización histórica. |
| Asientos y resultados calculados del libro mayor | `journal_entries`, `ledger` | Reconstruir movimientos por documento y comparar contra las transacciones calculadas por Manager. Importar asientos manuales como documentos propios. |
| `Tabs`, prototipos y campos personalizados | `BusinessModule`, `DocumentDefaults`, `custom_fields` | Mantener las funcionalidades habilitadas, valores por defecto y datos personalizados, incluyendo los tipos clásicos. |
| `Changes` | `audit.AuditEntry` | Preservar commit, GUID de cambio, operación, instante UTC, actor y valores antes/después que se puedan decodificar. Registrar referencias al respaldo histórico cuando el formato sea obsoleto. |
| `Emails` e `Images` | `emails`, `attachments` | Preservar historial, metadatos y contenido con archivos privados y verificación SHA-256. |
| `Blobs` y almacenamiento externo | `attachments.StoredFile` | Asociar archivo por hash, resolver cada referencia y documentar archivos faltantes. |
| `Users/<username>` y `UserPermissions` | `users`, `profiles`, `businesses.BusinessMembership` | Recrear identidad, asignación de empresa y permisos. Forzar activación de contraseña y MFA nuevos, y rotar las credenciales de servicio. Excluir sesiones, resets, secretos y demás credenciales originales del dataset operativo. |

La cobertura de todas las clases del origen utilizadas en una empresa se confirmará antes de declararla migrable. Las transacciones de inventario, nómina, activos, recurrencias y módulos especializados tendrán mapeos y pruebas propios habilitados a medida que sus apps alcancen paridad.

### 12.4. Controles de importación y estrategia de historial

La estrategia principal es **migrar el historial financiero completo** y mantener las relaciones con todos los documentos originales. Se reconstruirá el libro mayor de cada documento a partir de sus importes efectivos, reglas, tasas y configuraciones históricas, conservando trazabilidad a `legacy_object_id`. Se cotejarán los movimientos contra la referencia producida por Manager. Las reglas que generen diferencias se resolverán antes de autorizar el corte. Los saldos iniciales importados existentes se conservarán y contabilizarán una sola vez.

El importador tendrá restricción única sobre `(source_business_id, source_type_id, source_object_id)` en `LegacyObjectMap`, hash `source_checksum`, referencias de destino y estado. Se utilizarán llaves de idempotencia por ejecución, checkpoints por fase, validación de dependencias y bloqueo de importación por empresa. Un registro idéntico ya persistido se omitirá. Un registro cambiado se procesará mediante la estrategia definida para su estado y una eliminación se detectará por la comparación entre snapshots. El modo de simulación generará un informe de cargas, conflictos y registros omitidos o rechazados.

Durante la carga, la empresa destino permanecerá en estado `importing` y solo el actor de migración tendrá acceso de escritura. El historial de auditoría será visible para el administrador de migración. La importación se reanudará por checkpoints y su fase final marcará la empresa como `ready` únicamente tras la reconciliación completa. Las notificaciones, correos, numeración automática de documentos existentes y webhooks operativos permanecerán desactivados para los registros de importación. Se continuará la secuencia documental desde el valor histórico verificado.

Si una empresa requiere un alcance de datos reducido por limitaciones verificadas del legado, se documentará y someterá a aprobación interna otra estrategia de migración con saldos de apertura a una fecha acordada, cuentas por cobrar/pagar abiertas, existencias y el legado histórico disponible como consulta. En ese escenario los movimientos de apertura se identificarán explícitamente para evitar duplicidad con el historial posterior.

Comandos de gestión previstos para los ensayos y el corte.

```bash
python manage.py legacy_validate --source /ruta/snapshot_normalizado --settings=config.settings.staging
python manage.py legacy_import --source /ruta/snapshot_normalizado --business-id <uuid> --actor <superusuario> --dry-run --settings=config.settings.staging
python manage.py legacy_import --source /ruta/snapshot_normalizado --business-id <uuid> --actor <superusuario> --settings=config.settings.staging
python manage.py legacy_reconcile --business-id <uuid> --as-of 2026-12-19 --settings=config.settings.staging
```

Los comandos están implementados junto con la extracción, el informe reproducible por `import_run_id` y los comandos de corte `legacy_activate` y `legacy_freeze`. El procedimiento ejecutable está documentado en el [README](README.md). Las rutas locales tendrán separación física y protección de datos sensibles. Los snapshots y archivos de evidencia permanecerán cifrados, con controles de acceso y política de retención interna definida.

### 12.5. Reconciliación y criterios de aceptación migratoria

| Control por empresa y fecha de corte | Criterio de aceptación |
| --- | --- |
| Inventario de tipos y conteos | Cada tipo usado tiene mapeo, conteo conciliado y explicación documentada de cualquier registro técnico excluido. |
| Identificadores y FK | Correspondencia de UUID completa, cero duplicados y cero relaciones huérfanas operativas. |
| Datos de documentos y saldos | Fechas, referencias, monedas, importes, impuestos, cantidades, estados y vínculos coinciden con el origen a la precisión definida. |
| Libro mayor | Débitos y créditos balanceados en cada movimiento y total, con comparación por cuenta, documento y fecha contra Manager. |
| Informes financieros | Balance de comprobación, balance general, estado de resultados y saldos de caja/banco equivalentes al origen en moneda base y por período. |
| Cartera | Cuentas por cobrar/pagar por cliente/proveedor y factura, vencimientos, anticipos, créditos y conciliación de saldos pendientes. |
| Inventario y activos | Cantidades por artículo y ubicación, costos y valorización, saldos y depreciación/amortización si aplica. |
| Impuestos y divisas | Totales por impuesto, retenciones, moneda, tasa efectiva y ganancias/pérdidas cambiarias según el origen. |
| Auditoría y archivos | Historial recuperable hasta el alcance acordado y hashes validados de adjuntos, archivos e imágenes referenciados. |
| Roles | Permisos efectivos contrastados por usuario, empresa, módulo y operaciones sensibles. |
| Repetibilidad | Reejecución del mismo snapshot conserva conteos, relaciones, balances y movimientos. Simular interrupción de un lote y recuperación. |

La conciliación cubrirá la fecha final y períodos históricos representativos, incluyendo meses cerrados, operaciones multimoneda y años con datos. La comparación de partidas se hará con `Decimal`, en unidades mínimas de la moneda correspondiente. El criterio financiero será diferencia cero a la precisión monetaria acordada para los controles críticos. Cualquier diferencia, archivo faltante o excepción deberá tener una resolución explícita registrada. Contabilidad aprobará los resultados antes de habilitar la escritura de la empresa destino.

### 12.6. Ejecución de corte y rollback

1. **Piloto.** Seleccionar una empresa representativa, tomar una copia real, restaurarla en una instancia de Manager aislada y ejecutar la importación completa en staging. Medir duración, tamaño, tasas de error y tiempo de conciliación. Repetir hasta superar los criterios.
2. **Precarga.** Cuando las apps necesarias estén listas, importar un snapshot inicial a un entorno destino aislado o a una empresa no visible de producción. Manager seguirá siendo el único sistema de escritura operativa durante esta etapa.
3. **Ventana de cambio.** Congelar las escrituras de la empresa en Manager y sus integraciones. Confirmar que las tareas previas se completaron. Capturar un snapshot final de SQLite, archivos y usuarios, con el timestamp de corte y los informes de referencia.
4. **Actualización final.** Se puede usar `Changes` para priorizar objetos modificados, agrupados por commit, con claves y ticks originales. El conjunto final se comparará también mediante inventario y hashes de todos los `Objects`, para detectar actualizaciones, eliminaciones, cambios de formato o efectos de restauraciones que el historial no permita inferir. Si la precarga incremental no supera las pruebas de equivalencia, se ejecutará carga completa desde el snapshot final congelado.
5. **Reconciliar y autorizar.** Ejecutar nuevamente todas las comprobaciones, cerrar incidencias críticas, validar usuarios, permisos, secuencias, adjuntos, backup y conexión de integraciones. Obtener aprobación del responsable contable y del responsable operativo.
6. **Activar ExoticManager.** Cambiar la URL y credenciales de trabajo, habilitar las escrituras únicamente en el destino y activar suscripciones para eventos nuevos. Manager quedará en consulta de solo lectura para el equipo autorizado, como evidencia histórica durante el período de retención.
7. **Estabilización.** Realizar conciliaciones diarias durante los primeros días, revisar errores de API, cuentas pendientes, tiempos del worker y entregas de webhooks. Guardar el snapshot final inmutable y la copia PostgreSQL de arranque.

**Rollback previo a las primeras escrituras nuevas.** Reabrir Manager desde su estado congelado y dejar ExoticManager fuera de operación. Conservar evidencia del intento para su diagnóstico.

**Rollback después de la primera escritura en ExoticManager.** Congelar ambos sistemas, respaldar PostgreSQL y extraer el conjunto de cambios nuevos de manera trazable. Reconciliar cada operación contra Manager mediante un procedimiento de reversión/importación probado antes del corte o mediante un proceso contable supervisado. La reapertura de Manager exigirá verificación de la aplicación de esas operaciones para evitar su pérdida o doble contabilización. Ensayar esta situación durante la prueba de recuperación y definir el último momento de retorno simple antes de la activación.

La migración se realizará por empresa y únicamente cuando la cobertura funcional de sus datos esté disponible. El volumen, tiempo de congelación y responsables pendientes de confirmar quedarán definidos en el runbook específico del piloto.

## 13. Plan de ejecución

Estimación inicial en semanas-persona de desarrollo, suponiendo una persona dedicada y disponibilidad de apoyo contable para validar reglas y resultados. Las fases pueden solaparse con un equipo mayor según el grafo de dependencias. La estimación se revisará con el inventario real de producción en fase 0.

| Fase | Duración | Trabajo y entregables | Criterio de cierre |
| --- | --- | --- | --- |
| 0. Análisis y compatibilidad | 1–2 semanas | Inventario de modelos, pestañas, informes y datos reales, matriz de entornos y librerías, prueba ASGI + Channels + DRF + Vite, snapshot y extracción de muestra, contratos y reglas financieras prioritarios. | Prueba integrada arrancando, matriz de soporte, primer dataset `snake_case` y conciliación exploratoria. |
| 1. Plataforma Django/React | 2–3 semanas | Inicializar `ExoticManager/`, settings, PostgreSQL, Redis, usuario y admin, empresas y membresías, DRF, cliente generado, shell, menú por módulos, búsqueda estricta de identificadores, lint y CI. | Login, selección de empresa, CRUD de una app y WebSocket autenticado. Entornos aislados y contrato JSON verificado. |
| 2. Núcleo contable y catálogos | 3–4 semanas | Plan de cuentas, períodos, moneda, impuestos, numeración, contabilización, auditoría, clientes/proveedores, bancos y campos personalizados esenciales. | Asiento balanceado, cierre y rollback, concurrencia, permisos aislados y CRUD validado. |
| 3. Documentos y tesorería | 4–6 semanas | Órdenes de compra, facturas, pagos, recibos, líneas y asignaciones, flujos de reverso, vistas imprimibles y saldos. | Ciclo orden → factura → pago y venta → factura → recibo comprobado contra Manager, incluyendo impuestos y saldos parciales. |
| 4. Informes, realtime e integraciones | 3–4 semanas | Balance, resultados, libro mayor, cartera, indicadores, filtros, outbox y seis familias de webhook, reconexión WebSocket y observabilidad. | Conciliación monetaria, webhook firmado y recuperable, UI actualizada tras commit, permisos de informes y eventos probados. |
| 5. ETL productivo y piloto | 2–3 semanas | Completar importador de P0, carga idempotente, importación de historial de correos y de adjuntos con sus modelos mínimos, reconciliación, herramientas de corte y pruebas con datos reales. | Importación de empresa piloto reproducible con controles críticos conciliados y cobertura de módulos usados verificada. |
| 6. Estabilización y entrega MVP | 2–3 semanas | Staging equivalente, pruebas de carga y recuperación, accesibilidad y regresiones, documentación operativa y UAT. | Criterios de la sección 14 superados y corte del piloto autorizado cuando todos sus módulos estén disponibles. |
| 7. Ciclo contable ampliado (P1) | 8–16 semanas | Órdenes/cotizaciones de venta y compra, recepciones/entregas, inventario y valoración, conciliaciones, notas, proyectos, interfaz completa de adjuntos, backups y configuración avanzada. | Flujos P1 conciliados, apps y migraciones propias, ETL actualizado para cada clase de datos. |
| 8. Paridad especializada (P2) | 10–20+ semanas | Nómina, activos fijos/intangibles, inversiones, capital, proyectos, producción, recurrencias, portales y administración restante. | Cada módulo pasa pruebas de paridad aplicables, migración de empresas restantes y UAT de sus procesos reales. |
| 9. Adopción y guía de inicio (transversal) | 1–2 semanas | Showcase contextual en el primer acceso, recorrido por empresas y módulos autorizados, progreso persistente por usuario, pausa, reanudación, omisión y repetición, accesibilidad y capacitación operativa. | Un usuario nuevo completa la guía con sus permisos sin modificar datos contables, conserva el progreso entre sesiones y puede volver a abrirla. Un usuario existente mantiene su acceso habitual. |

El MVP representa **17–25 semanas-persona** de desarrollo e incluye el piloto de migración. La paridad funcional ampliada requiere aproximadamente **36–63+ semanas-persona** (incluida la fase de adopción). La magnitud real de los datos, las reglas contables especializadas y los módulos usados por cada empresa determinarán la planificación detallada. El traslado operativo de una empresa exige disponibilidad de todos sus módulos necesarios, incluso si pertenecen a P1/P2.

### 13.1. Primera iteración implementable

Inicializar el proyecto dentro del directorio existente `ExoticManager/`, con un entorno virtual de Python 3.13 y dependencias aprobadas en la matriz de fase 0. Los siguientes comandos ilustran el punto de partida.

```bash
cd ExoticManager
uv init --bare --python 3.13
uv add 'django>=6.1,<6.2' djangorestframework 'psycopg[binary]' django-vite 'channels[daphne]' channels-redis drf-spectacular
uv add --dev ruff mypy django-stubs djangorestframework-stubs pytest pytest-django
uv run django-admin startproject config .
mkdir -p apps/users apps/businesses apps/customers
touch apps/__init__.py
uv run python manage.py startapp users apps/users
uv run python manage.py startapp businesses apps/businesses
uv run python manage.py startapp customers apps/customers
npm create vite@latest frontend -- --template react-ts
```

Para Django 6.0 se ajustará la restricción inicial tras la prueba de compatibilidad. Después de ejecutar el bootstrap se configurarán los `AppConfig.name` como `apps.users`, `apps.businesses` y `apps.customers`, los scopes de settings, PostgreSQL y el usuario personalizado antes de crear las primeras migraciones. Se inicializarán Tailwind 4, React, Vite, `django-vite`, Channels, admin y la autenticación de DRF. Los archivos de lock se versionarán. Las configuraciones generadas se adaptarán a la estructura de este plan.

La primera entrega vertical será autenticación → selección de empresa → menú autorizado → alta/edición de cliente → auditoría y evento confirmado → actualización en vivo y entrega de webhook. Se comprobarán adicionalmente el rechazo de claves CamelCase, la reversión ante un error dentro de la transacción y la prohibición de leer o editar clientes de otra empresa. Este recorrido validará la arquitectura sin depender del desarrollo simultáneo de todos los módulos financieros.

## 14. Pruebas y criterios de aceptación

| Área | Verificación obligatoria antes de liberar una funcionalidad |
| --- | --- |
| Contrato | JSON recursivo exclusivamente `snake_case`, rechazo de alias heredados y duplicados, esquemas y tipos cliente sincronizados. |
| Negocio | Reglas de cálculo, estados, descuentos, impuestos, retenciones, fechas y moneda comprobadas con fixtures. |
| Integridad | Doble partida, bloqueos de período, rollback de lotes, concurrencia real PostgreSQL, numeración y asignaciones sin duplicidad. |
| Seguridad | Acceso multiempresa y roles comprobados en API, admin, informes, WebSocket y adjuntos, con permisos en listados, detalles y mutaciones. |
| Webhooks | Evento en transacción confirmada, cero entrega en rollback, entrega firmada, reintentos, recuperación tras fallo del worker y deduplicación. |
| Migraciones | `makemigrations --check --dry-run`, construcción del esquema desde vacío y evolución desde la versión anterior, además de ETL repetible y reconciliación con Manager. |
| Frontend | `tsc --noEmit`, lint, pruebas de interacción y pruebas E2E con Playwright para flujos por rol, desktop/móvil y recarga de rutas profundas. |
| ASGI | Handshake y autenticación WebSocket, origen permitido, desconexión/reconexión, aislamiento multiempresa y funcionamiento con dos procesos web. |
| Infraestructura | Pruebas de despliegue, `python manage.py check --deploy`, backup/restauración, monitoreo y salud de dependencias. |

Además de pruebas unitarias con `pytest`, se incluirán pruebas de integración DRF, `TransactionTestCase` o pruebas pytest transaccionales reales, Channels `WebsocketCommunicator`, pruebas de webhooks con receptor controlado y un conjunto de casos financieros de referencia extraído de empresas de ensayo en ManagerServer. El pipeline de CI ejecutará PostgreSQL y Redis de pruebas y conservará los informes de paridad de cada release candidata.

Los criterios de rendimiento se definirán con mediciones sobre datos representativos. Como objetivo inicial, medir p95 ≤ 300 ms en listados ordinarios paginados y p95 ≤ 700 ms en escrituras CRUD sin reportes pesados, con carga concurrente de 20 usuarios. Se fijarán objetivos específicos de volumen para libros mayores, reportes, exportaciones y procesamiento de webhooks durante la validación de fase 0.

La definición de terminado de una entrada de menú exige su app instalada, modelos y migraciones propios, permisos, endpoints DRF cuando corresponda, UI React usable, reglas de negocio verificadas, tipado, registro de auditoría donde aplique, contrato JSON estricto y mapeo de migración si existe una entidad equivalente en Manager.


### Avance incremental de la fase 7

- Incremento comercial y de adjuntos verificado en [VERIFICACION_FASE_7.md](VERIFICACION_FASE_7.md).
- Logística física verificada en [VERIFICACION_FASE_7_INVENTARIO.md](VERIFICACION_FASE_7_INVENTARIO.md). Comprende almacenes, recepciones, entregas, traslados, cantidades pendientes por orden, movimientos compensatorios y consulta histórica.
- La [verificación de valoración y bajas](VERIFICACION_FASE_7_VALORACION.md) cubre propiedad de unidades, costo promedio móvil, costo de ventas, bajas a gasto general, reversión y comparación con los informes oficiales de ManagerServer en un escenario de promedio ponderado. El método original del catálogo se conserva.
- La [verificación de tesorería](VERIFICACION_FASE_7_TESORERIA.md) cubre transferencias entre bancos y caja, diferencias de cambio según tasas efectivas, conciliaciones de extractos con selección persistente, protección del corte, reversión, importación histórica de transferencias compatibles y conciliaciones resueltas.
- La [verificación de notas de crédito y débito](VERIFICACION_FASE_7_NOTAS.md) cubre ajustes monetarios, recálculo de impuestos, cartera, saldo a favor, aplicaciones posteriores, devoluciones bancarias, divisas y reversos. El ETL concilia las notas no inventariables compatibles.
- FIFO implementado con asignaciones por lote, conciliación de salidas y reversión auditable. Las [devoluciones valoradas con referencia a la factura original](VERIFICACION_FASE_7_DEVOLUCIONES.md) se verificaron en los tres métodos y en ETL con ManagerServer. Costo manual fechado y ajustes explícitos de valor implementados. La [apertura de inventario, los enlaces posteriores de documentos físicos y los costos adicionales de adquisición](VERIFICACION_FASE_8_INVENTARIO_HISTORICO.md) se verificaron también en migración nativa. La [facturación y el movimiento simultáneo](VERIFICACION_FASE_7_FACTURA_FISICA.md) están implementados. Los ajustes retrospectivos que alteran consumos ya contabilizados y otras variantes históricas requieren homologación específica. Los tres métodos de valoración y documentos físicos compatibles ya se verificaron contra ManagerServer en el [ETL de inventario](VERIFICACION_FASE_7_ETL_INVENTARIO.md). Los bloqueos de migración se mantienen para las clases sin equivalencia conciliada.

- [Proyectos y presupuestos](VERIFICACION_FASE_7_PROYECTOS.md) verificados con imputación por línea, rentabilidad, presupuesto, reversos y migración conciliada con el informe oficial.

- [Copias y recuperación PostgreSQL](VERIFICACION_FASE_7_COPIAS.md) verificadas en ambos entornos mediante descarga, comparación íntegra por tabla y restauración aislada.
- [Plantillas documentales, PDF y correo operativo](VERIFICACION_FASE_7_CORREO_PLANTILLAS.md) verificados con presentación por documento, envío persistido, receptor SMTP de ensayo y migración nativa de pies y plantillas.
- [Reglas bancarias y extractos](VERIFICACION_FASE_7_REGLAS_BANCARIAS.md) verificados con reglas nativas, importación idempotente, sugerencias, borradores y contabilización de tesorería.
- [Campos personalizados ampliados](VERIFICACION_FASE_7_CAMPOS_PERSONALIZADOS.md) verificados en catálogos, documentos, partidas, PDF, conversión y migración nativa.

### Fase 8 — Paridad especializada

- [Activos fijos, intangibles, depreciación y amortización](VERIFICACION_FASE_8_ACTIVOS.md) verificados en operaciones, reversos y migración nativa, incluida la [apertura y disposición histórica](VERIFICACION_FASE_8_DISPOSICIONES.md).

- [Empleados, nómina y reclamaciones de gastos](VERIFICACION_FASE_8_NOMINA_GASTOS.md) verificados con pagos, reembolsos, reversos e importación nativa conciliada.

- [Inversiones, cuentas de capital y especiales](VERIFICACION_FASE_8_SUBMAYORES.md) verificados con valoración, costo promedio, reversos y migración nativa. La [apertura de submayores, las tasas iniciales y la valoración histórica de inversiones](VERIFICACION_FASE_8_APERTURAS_VALORACIONES.md) se conciliaron también con los informes oficiales.

- [Recargos por mora, tiempo facturable y retenciones](VERIFICACION_FASE_8_SERVICIOS.md) verificados con cartera, devengos, certificados, reversos y migración nativa conciliada.

- [Administración, portal de clientes y recurrencias](VERIFICACION_FASE_8_ADMINISTRACION.md) verificados en staging, con migración nativa de carpetas, portales y plantillas recurrentes.

- [Kits de inventario y órdenes de producción](VERIFICACION_FASE_8_PRODUCCION.md) verificados con venta, consumo de materiales, absorción de costos, reversión y migración nativa conciliada.

- [Campos personalizados especializados](VERIFICACION_FASE_8_CAMPOS_ESPECIALIZADOS.md) disponibles en catálogos, documentos y partidas compatibles.

### Fase 9 — Adopción y guía de inicio

La guía de inicio es una fase transversal que puede ejecutarse en paralelo con los incrementos de las fases 7 y 8. Inicia automáticamente para las cuentas que todavía no han iniciado sesión al momento de la introducción del recorrido. La app `onboarding` registra el estado por usuario y versión de guía en PostgreSQL, con actualización condicional por `If-Match`.

El recorrido selecciona una empresa accesible, presenta la navegación, búsqueda exacta, catálogos, ciclos de ventas y compras, inventario, tesorería e informes según los módulos disponibles. Abre las pantallas reales y resalta sus elementos relevantes. El usuario puede avanzar, retroceder, pausar, omitir o completar la guía. Puede reiniciarla con el botón Guía. La guía adapta las instrucciones a permisos de consulta o edición y funciona con teclado y ventana móvil. Los usuarios existentes con acceso previo quedan habilitados para abrir la guía a demanda.

Los criterios de verificación incluyen aislamiento por usuario y empresa, acceso exclusivamente por sesión autenticada, persistencia y consistencia concurrente del progreso, compatibilidad con los flujos de negocio y accesibilidad WCAG A/AA.

### Condiciones pendientes de aceptación productiva

Se deberá ejecutar el diagnóstico de cobertura sobre el respaldo real de la empresa piloto y resolver las variantes que el importador identifique. Las principales variantes históricas aún pendientes de homologación específica incluyen:

- Pagos parciales registrados como saldos iniciales de facturas y asignaciones de cartera directamente desde asientos.
- Movimientos directos de inventario en recibos, pagos y asientos, notas de inventario sin factura original, devoluciones de kits y recetas históricas modificadas.
- Cambios retrospectivos de valoración que afecten consumos ya contabilizados y variantes de documentos físicos con imputaciones contables adicionales.
- Revaluación de saldos monetarios por tasas posteriores, posiciones cortas de inversión, documentos de variantes contables especiales, conciliaciones bancarias con diferencias e informes o campos cuyo formato de origen no tenga equivalencia.

El preflight y la conciliación del ETL detienen estos casos para permitir su resolución antes del corte. La exportación de las extensiones de script históricas conserva su contenido como registro archivado. La ejecución de código requiere una integración homologada para ExoticManager.

El cierre de negocio contempla el respaldo real, los usuarios y responsables contables, la validación de resultados con ManagerServer y una ventana de corte aprobada conforme al [runbook](infra/RUNBOOK_STAGING.md).
