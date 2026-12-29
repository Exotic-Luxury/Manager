# ExoticManager

Sistema interno de gestión desarrollado con Django y React. El [estado de entrega y verificación técnica](VERIFICACION_FINAL.md) resume la calificación del proyecto. El alcance y el avance de las fases están descritos en el [plan de implementación](PLAN_IMPLEMENTACION.md) y en los informes de verificación de [fases 0 y 1](VERIFICACION_FASES_0_1.md), [fase 2](VERIFICACION_FASE_2.md), [fase 3](VERIFICACION_FASE_3.md), [fase 4](VERIFICACION_FASE_4.md), [fase 5](VERIFICACION_FASE_5.md), [fase 6](VERIFICACION_FASE_6.md) y [avance de fase 7](VERIFICACION_FASE_7.md).

## Ejecutar en local

El [runbook de desarrollo](infra/RUNBOOK_DEV.md) detalla la preparación de la primera cuenta, el arranque con recarga en caliente, las pruebas, el diagnóstico y la parada. El entorno utiliza Python 3.13, Node.js 24 LTS o una versión compatible con el frontend, [uv](https://docs.astral.sh/uv/getting-started/installation/) y Docker Compose.

Ejecutar los siguientes comandos desde `ExoticManager/`. Si ya existe `.venv`, se reutiliza. Para revisar cambios de dependencias antes de aplicarlos, usa `uv sync --locked --inexact --dry-run`. Los comandos con `--no-sync` ejecutan el entorno instalado sin sincronizarlo.

```bash
if [ ! -f .env ]; then
  cp .env.example .env
fi
if [ -x .venv/bin/uv ] && ! command -v uv >/dev/null; then
  export PATH="$PWD/.venv/bin:$PATH"
fi
docker compose --env-file .env -f infra/compose.yaml up -d --wait postgres redis
if [ ! -e .venv ] && [ ! -L .venv ]; then
  uv sync --locked --inexact
fi
uv run --no-sync --env-file .env python manage.py migrate --noinput
npm --prefix frontend ci
npm --prefix frontend run build
uv run --no-sync --env-file .env python manage.py collectstatic --noinput
uv run --no-sync --env-file .env python manage.py createsuperuser
VITE_DEV=0 uv run --no-sync --env-file .env python manage.py runserver 127.0.0.1:8010
```

Abrir [ExoticManager](http://127.0.0.1:8010/) o [Django Admin](http://127.0.0.1:8010/admin/). El superusuario puede crear empresas desde la aplicación, habilitar módulos y asignar membresías desde el administrador.

PostgreSQL escucha exclusivamente en `127.0.0.1:55432` y Redis en `127.0.0.1:56379`, dentro de servicios del proyecto aislados de otros contenedores locales. Los datos se conservan en el volumen Docker del proyecto. `config.settings.local` usa valores de desarrollo. Para staging y producción se define explícitamente `DJANGO_SETTINGS_MODULE` y las variables requeridas en los respectivos settings. Las credenciales SMTP se suministrarán por entorno cuando se habilite el correo operativo.

Para desarrollar React con HMR, ejecutar los siguientes procesos en terminales independientes.

```bash
npm --prefix frontend run dev
VITE_DEV=1 uv run --no-sync --env-file .env python manage.py runserver 127.0.0.1:8010
uv run --no-sync --env-file .env python manage.py dispatch_events
```

El worker entrega los webhooks persistidos. Las suscripciones están limitadas a destinos declarados en `WEBHOOK_ALLOWED_HOSTS`. El entorno de producción exige HTTPS.

## Empresa de demostración y extracción

La muestra versionada contiene identificadores sintéticos creados mediante una instancia aislada del ManagerServer del repositorio. Para cargarla en una empresa local que pueda consultarse desde React, ejecutar el comando siguiente.

```bash
read -rsp 'Contraseña de demostración: ' EXOTIC_DEMO_PASSWORD
echo
export EXOTIC_DEMO_PASSWORD
uv run --no-sync --env-file .env python manage.py seed_reference_demo --snapshot tests/fixtures/reference_sample.json
```

Entrar con `exotic_demo` y la contraseña indicada. La cuenta se limita a la empresa piloto. El comando permite reejecutar el mismo conjunto de registros sin duplicar identificadores.

El ensayo completo requiere compilar primero el ManagerServer original con .NET 10. Se ejecuta dentro de una carpeta temporal, crea registros de muestra, toma una copia SQLite con el servidor detenido y exporta el dataset normalizado.

```bash
dotnet build ../ManagerServer/ManagerServer.csproj
uv run --no-sync python scripts/legacy_export/probe.py
```

El resultado local queda bajo `var/legacy_probe/` con el snapshot `pilot.manager`, manifiesto `pilot.json`, SHA-256, recuento de objetos y conciliación de una factura. La carga de referencia es el alcance exploratorio de fase 0, y el flujo histórico de fase 5 se documenta al final de este archivo.

## Búsqueda estricta de identificadores

La búsqueda por código y referencia es sensible a mayúsculas y espacios. Utiliza filtros exactos de PostgreSQL e índices por empresa. La respuesta puede contener varias coincidencias cuando los registros comparten identificador.

| Recurso | Ejemplo de filtro |
| --- | --- |
| Clientes y proveedores | `customers/?code=C-001` |
| Inventario | `inventory_items/?item_code=INV-001` |
| Productos o servicios no inventariables | `non_inventory_items/?code=S-001` |
| Órdenes de compra y venta | `purchase_orders/?reference=PO-001` |
| Facturas de compra y venta | `sales_invoices/?reference=FV-001` |
| Todos los módulos autorizados | `search/?q=INV-001` |

El prefijo común es `/api/v1/businesses/{business_id}/`. Para buscar un campo específico entre módulos, utilizar exactamente uno de `code`, `item_code` o `reference` en el endpoint `search/`. Los nombres de campos de API usan exclusivamente `snake_case`.

## Validar el proyecto

```bash
uv run --no-sync --env-file .env ruff check apps config tests manage.py
uv run --no-sync --env-file .env mypy apps config manage.py
uv run --no-sync --env-file .env python manage.py check
uv run --no-sync --env-file .env python manage.py makemigrations --check --dry-run
DJANGO_SETTINGS_MODULE=config.settings.test uv run --no-sync --env-file .env pytest -q
mkdir -p var
uv run --no-sync --env-file .env python manage.py spectacular --file var/openapi.yaml --validate --fail-on-warn
npm --prefix frontend run api:types
npm --prefix frontend run build
```

Pruebas de navegador con una instancia local ya iniciada, la empresa piloto cargada, la guía inicial omitida o completada y `EXOTIC_DEMO_PASSWORD` exportada en la terminal de pruebas.

```bash
cd frontend
npx playwright install chromium
npm run test:e2e
```

La segunda prueba E2E verifica comunicación Redis entre dos instancias ASGI si se especifica `E2E_SECOND_BASE_URL=http://127.0.0.1:8011` y esa segunda instancia está iniciada. Las pruebas backend utilizan PostgreSQL y Redis reales en un entorno de pruebas separado. El flujo de CI está en [exoticmanager.yml](../.github/workflows/exoticmanager.yml).

## Fase 2: núcleo contable y catálogos

La navegación incorpora Plan de cuentas y libro mayor, Asientos contables, Saldos iniciales, Bancos y caja, Monedas, Impuestos, Divisiones, Campos personalizados, Preferencias e Historial. Los catálogos de clientes, proveedores y artículos permiten editar sus cuentas, monedas y datos de configuración. Cada módulo tiene sus modelos y migraciones propios.

Antes de registrar movimientos de una empresa, crear sus grupos y cuentas, habilitar las monedas y tasas necesarias, y definir un período abierto. La moneda base se habilita al crear la empresa y queda fija para conservar el histórico. Las secuencias `AS-`, `RV-` y `SI-` se inicializan automáticamente. El catálogo global de monedas incluye referencias de uso frecuente y admite nuevas monedas con precisión definida por un superusuario en Django Admin.

Las siguientes rutas parten de `/api/v1/businesses/{business_id}/`.

| Recurso | Operación |
| --- | --- |
| `ledger/account_groups/` y `ledger/accounts/` | Crear, consultar y editar el plan de cuentas. |
| `ledger/periods/` | Definir períodos no solapados. |
| `ledger/periods/{id}/close/` | Cerrar un período como administrador de empresa. |
| `ledger/sequences/` | Consultar y configurar numeración autorizada. |
| `currencies/`, `currencies/rates/` | Habilitar divisas y tasas vigentes. |
| `taxes/codes/`, `taxes/rates/`, `taxes/calculate/` | Publicar tarifas y calcular sus componentes. |
| `bank_and_cash_accounts/`, `divisions/` | Catálogos con relaciones contables y saldos de bancos. |
| `custom_fields/definitions/` y `custom_fields/values/{resource}/{id}/` | Definir y asignar campos personalizados. |
| `journal_entries/` | Crear o modificar borradores de asientos. |
| `journal_entries/{id}/post/` y `journal_entries/{id}/reverse/` | Contabilizar y emitir un reverso. |
| `opening_balances/` | Contabilizar una apertura única por empresa antes de otros movimientos. |
| `ledger/postings/`, `ledger/trial_balance/` | Consultar movimientos y balance de comprobación. |
| `audit/` | Consultar el historial permitido por empresa y módulo. |

Los importes decimales de las solicitudes contables se envían como cadenas y las actualizaciones, cierres, contabilizaciones y reversos utilizan `If-Match` con la versión actual del documento. El libro mayor conserva la equivalencia en moneda base y la tasa histórica. Las tarifas de impuestos publicadas son versiones inmutables.

La comprobación operativa de integridad es de solo lectura.

```bash
uv run --no-sync python manage.py verify_ledger
uv run --no-sync python manage.py verify_ledger --business-id UUID_DE_EMPRESA
```

El comando revisa movimientos confirmados y balanceados y su vínculo con los documentos de origen. Las pruebas de fase 2 incluyen violaciones directas de PostgreSQL, rollback después de generar movimientos, cierres concurrentes y reversos en otra fecha.

Consultar [el informe de verificación de la fase 2](VERIFICACION_FASE_2.md) para el alcance y los resultados.

## Fase 3 — Documentos y tesorería

Los módulos de órdenes de compra, facturas de compra y venta, pagos y recibos permiten registrar borradores, consultar documentos, contabilizar facturas y movimientos de tesorería, emitir y cancelar órdenes, revertir operaciones y consultar saldos pendientes. La interfaz enlaza la orden con su factura y la factura con el registro del pago o recibo. Cada documento tiene una vista imprimible y acceso al movimiento contable asociado cuando corresponde.

Antes de operar, configurar las cuentas de cartera de proveedores y clientes, las cuentas de los productos, las tarifas tributarias, los bancos con su moneda y los períodos contables abiertos. En Preferencias de empresa se puede establecer la cuenta de diferencias de cambio y redondeo y la contrapartida para impuestos de inversión del sujeto pasivo. Las retenciones de documento utilizan la cuenta de impuesto seleccionada en el propio documento.

### API

El prefijo es `/api/v1/businesses/{business_id}/`.

| Recurso | Acciones |
| --- | --- |
| `purchase_orders/` | Crear borrador, consultar, editar y eliminar borrador. |
| `purchase_orders/{id}/issue/`, `purchase_orders/{id}/cancel/` | Emitir y cancelar órdenes. |
| `purchase_invoices/`, `sales_invoices/` | Registrar borradores con líneas, impuestos, descuentos, retenciones y vencimientos. |
| `payments/`, `receipts/` | Registrar asignaciones a facturas, anticipos y líneas directas de tesorería. |
| `{resource}/{id}/post/`, `{resource}/{id}/reverse/` | Contabilizar y revertir facturas, pagos y recibos. |
| `bank_and_cash_accounts/{id}/statement/` | Consultar movimientos, saldo inicial y final, ingresos y egresos por `date_from` y `date_to`. |

Las creaciones admiten la cabecera `Idempotency-Key` y las mutaciones de documentos existentes requieren `If-Match` con su versión. Las listas admiten `reference` exacta, `status`, `party_id`, `date_from` y `date_to`. Los importes decimales se transmiten como cadenas.

En las facturas de compra con orden asociada, el encabezado utiliza `purchase_order_id` y cada línea su correspondiente `purchase_order_line_id`. Los pagos y recibos distinguen `amount` (importe en la moneda del movimiento) de `invoice_amount` (importe en la moneda de la factura). Al contabilizar se calcula la porción del valor histórico de cartera en moneda base y la diferencia de cambio correspondiente.

Un anticipo se registra mediante `advance_amount`. Su aplicación posterior indica `advance_from_id`, mantiene `bank_account_id` vacío y contiene únicamente asignaciones a facturas. Los eventos y la auditoría de los documentos y de los cambios de saldo se registran dentro de la transacción que confirma los movimientos.

### Conciliación y pruebas

```bash
uv run --no-sync python manage.py verify_ledger
uv run --no-sync python manage.py verify_trade
```

`verify_trade` concilia por cuenta contable las facturas, las asignaciones, los anticipos y los movimientos bancarios originados por pagos y recibos. Ambos comprobadores utilizan una transacción de lectura repetible. Para comparar los resultados de las operaciones sintéticas contra ManagerServer y la base aislada del navegador, con el binario local de ManagerServer compilado, ejecutar:

```bash
uv run --no-sync python scripts/legacy_export/trade_probe.py --exotic-fixture-db exoticmanager_phase3_e2e
```

Consultar el [informe de verificación de la fase 3](VERIFICACION_FASE_3.md) para el estado de las pruebas, las conciliaciones y sus datos de origen.

## Fase 4 — Informes, integraciones y observabilidad

La navegación incluye Informes financieros e Integraciones y webhooks. El resumen de empresa muestra indicadores de liquidez, cartera, ingresos, gastos y evolución mensual a los usuarios autorizados para consultar informes.

### Informes financieros

Todos parten de `/api/v1/businesses/{business_id}/reports/`. Se calculan en moneda base a partir de los movimientos confirmados y las asignaciones vigentes al corte, en una transacción de lectura repetible. En el balance general, el resultado acumulado forma parte del patrimonio. Los auxiliares de cartera muestran anticipos y distinguen los movimientos registrados directamente en las cuentas de control.

| Recurso | Filtros |
| --- | --- |
| `trial_balance/` | `date_from`, `date_to`, `division_id` |
| `balance_sheet/` | `date_to`, `comparison_date_to`, `division_id` |
| `profit_and_loss/` | `date_from`, `date_to`, `comparison_date_from`, `comparison_date_to`, `division_id` |
| `general_ledger/` | `account_id`, `date_from`, `date_to`, `division_id`, `page`, `page_size` |
| `portfolio/` | `side=receivable` o `side=payable`, `date_to`, `party_id`, `overdue_only`, `page`, `page_size` |
| `bank_balances/` | `date_from`, `date_to`, `division_id` |
| `dashboard/` | `date_from`, `date_to` |
| `saved/` | CRUD de filtros guardados por usuario y empresa. |

Los informes tabulares admiten `export=csv` y una vista imprimible. Los saldos de apertura se calculan hasta el día anterior a `date_from`. El libro mayor conserva el saldo corrido independientemente de la página consultada. Los informes de cartera y bancos aplican adicionalmente los permisos de los módulos propietarios. Si una selección de división contiene solo parte de un asiento, el informe muestra la diferencia resultante.

La siguiente comprobación concilia los tres niveles financieros contra PostgreSQL.

```bash
uv run --no-sync python manage.py verify_ledger
uv run --no-sync python manage.py verify_trade
uv run --no-sync python manage.py verify_reports
```

`verify_reports` admite `--business-id`, `--date-from` y `--date-to`. Por defecto, la fecha de corte incluye el último movimiento contabilizado si este es posterior a la fecha actual.

### Integraciones y webhooks

Los administradores pueden gestionar suscripciones y eventos de compra, facturas de compra y venta, pagos, recibos y clientes. La API bajo `integrations/` ofrece `webhook_subscriptions/`, `deliveries/`, `events/`, `settings/`, `metrics/`, `catalog/` y `credentials/`. El historial de entregas conserva códigos HTTP, intentos, duración y estado. Las operaciones de rotación, actualización y reenvío requieren `If-Match` donde corresponda.

Configurar `WEBHOOK_ALLOWED_HOSTS` con nombres de host exactos. El puerto HTTPS permitido por defecto es 443; se pueden habilitar otros mediante `WEBHOOK_ALLOWED_PORTS`. Los destinos privados requieren además `WEBHOOK_ALLOWED_PRIVATE_HOSTS`. Se rechazan redirecciones, destinos de enlace local y direcciones de red prohibidas. La IP resuelta se fija para la conexión y HTTPS conserva el nombre del host para la validación TLS. En local se admite HTTP mediante `WEBHOOK_ALLOW_HTTP=1` para receptores de prueba expresamente autorizados.

Los secretos se cifran. `WEBHOOK_ENCRYPTION_KEYS` permite especificar claves Fernet dedicadas separadas por comas, primero la clave activa y después las anteriores para descifrado. El mecanismo heredado basado en `SECRET_KEY` permite conservar los secretos ya almacenados. El secreto de firma puede rotarse independientemente desde la aplicación.

El receptor recibe estas cabeceras.

- `X-Exotic-Event-Id` y `X-Exotic-Delivery-Id`, identificadores estables entre intentos.
- `X-Exotic-Timestamp`, timestamp Unix en segundos.
- `X-Exotic-Signature`, HMAC-SHA256 en hexadecimal con prefijo `sha256=`.

La firma se calcula sobre `timestamp + b"." + cuerpo_http`, usando los bytes exactos del cuerpo. El receptor debe comprobar la firma con comparación constante, validar una ventana temporal (por ejemplo, cinco minutos) y deduplicar `event_id` junto con el procesamiento del evento en su propia transacción. Una entrega puede llegar más de una vez o fuera de orden; `aggregate_version` identifica la versión confirmada.

Los intentos transitorios se reprograman con backoff exponencial, jitter y un máximo de cinco intentos por ciclo. Se respetan las solicitudes `Retry-After` con un límite de una hora. Los errores HTTP permanentes quedan disponibles para reenvío manual, que conserva el historial. Los leases vencidos recuperan entregas abandonadas. El modo de mantenimiento conserva los eventos y evita crear entregas históricas; las entregas pendientes se suspenden mientras está activo y las que ya están en curso pueden completar su intento.

### Credenciales de servicio

En Integraciones se crean credenciales por empresa y módulo, con permisos de lectura o escritura, vencimiento y revocación. El token se muestra una vez al crearlo o rotarlo. Se utiliza mediante `Authorization: Bearer <token>` y sus escrituras se vinculan a la credencial en el historial de auditoría. Sus permisos se intersectan con los permisos vigentes de su emisor. Las operaciones administrativas de empresa requieren una sesión autorizada.

### Observabilidad y tiempo real

Los endpoints `/health/live/` y `/health/ready/` distinguen el proceso HTTP de la disponibilidad de PostgreSQL y Redis. `/health/` conserva el acceso al chequeo de disponibilidad. El worker registra su heartbeat, y la UI de integraciones muestra su estado y la antigüedad de las entregas pendientes.

`/metrics/` expone métricas Prometheus de solicitudes, histogramas de latencia, conexiones PostgreSQL, actividad de WebSocket, outbox, intentos de entrega y workers. Se requiere sesión de superusuario o `Authorization: Bearer <OBSERVABILITY_METRICS_TOKEN>` configurado por entorno. Los contadores HTTP/ASGI corresponden a cada proceso; los valores de cola y conexiones PostgreSQL son compartidos por la base y se agregan entre réplicas mediante `max`. Los logs son JSON con identificadores de solicitud, rutas, estados y latencias. Los cuerpos, tokens y secretos de webhook quedan fuera de los logs operativos.

El socket autentica la sesión Django y revalida permisos y caducidad. La reconexión del navegador aplica backoff con jitter y resincroniza las consultas REST. Las invalidaciones genéricas de informes permiten refrescar saldos sin difundir identificadores de módulos restringidos.

Consultar el [informe de verificación de la fase 4](VERIFICACION_FASE_4.md) para los resultados contables y operativos.

## Fase 5 — ETL histórico desde ManagerServer

El importador trabaja con un respaldo completo y congelado por empresa. La extracción conserva la evidencia SQLite original y descodifica Protobuf con las clases de la versión de ManagerServer compilada en este repositorio. Además restaura una copia desechable de la empresa para obtener informes oficiales y vistas de documentos por la API v4. El backend de ExoticManager usa exclusivamente el dataset canónico `snake_case`.

### Ensayo reproducible

Ejecute los siguientes comandos desde `ExoticManager/`.

```bash
dotnet build ../ManagerServer/ManagerServer.csproj
dotnet build scripts/legacy_export/decoder/Decoder.csproj
uv run --no-sync python scripts/legacy_export/pilot.py var/piloto_historico
uv run --no-sync python manage.py legacy_validate --source var/piloto_historico/bundle
```

El piloto crea datos sintéticos en una instancia aislada de ManagerServer. Incluye tres ejercicios, un saldo inicial, una factura en USD y su tasa histórica, compras, ventas, asignaciones de cartera, cierre contable, campos personalizados, permisos y archivos. También se conserva una muestra reproducible en `tests/fixtures/legacy_pilot/`. Los informes de referencia se generan en una restauración independiente y los originales quedan intactos.

### Migración de una empresa existente

Compile el lector con la misma versión del Manager que generó el respaldo. La versión de esquema validada en este ensayo es 419. Para esquemas anteriores, restaure y actualice una copia aislada con la versión compatible de Manager antes de la extracción. Establezca un UUID de origen persistente para esa empresa durante todas las ejecuciones.

```bash
uv run --no-sync python scripts/legacy_export/export.py /ruta/empresa.manager.tar \
    var/empresa_migracion \
    --business-id <uuid-origen> --name "Empresa" --as-of 2026-12-19

uv run --no-sync python manage.py legacy_validate --source var/empresa_migracion

uv run --no-sync python manage.py legacy_import --source var/empresa_migracion \
    --business-id <uuid-destino-nuevo> --actor <superusuario> --dry-run

uv run --no-sync python manage.py legacy_import --source var/empresa_migracion \
    --business-id <uuid-destino-nuevo> --actor <superusuario>

uv run --no-sync python manage.py legacy_reconcile --business-id <uuid-destino-nuevo>
uv run --no-sync python manage.py verify_ledger --business-id <uuid-destino-nuevo>
uv run --no-sync python manage.py verify_trade --business-id <uuid-destino-nuevo>
uv run --no-sync python manage.py verify_reports --business-id <uuid-destino-nuevo>
```

Para un archivo SQLite `.manager` con adjuntos externos, añada `--blobs /ruta/Blobs`. Si el código de moneda base falta en Manager, indique `--base-currency` con el código confirmado por contabilidad. `--as-of` especifica la fecha de referencia para la reconciliación, ampliada automáticamente hasta la última transacción existente.

Las ejecuciones guardan inventario, correspondencias de GUID, checksums, checkpoints, incidencias y resultados en el administrador. Los documentos se contabilizan con los servicios del núcleo y las restricciones PostgreSQL. La simulación ejecuta todas las fases y revierte su transacción. La repetición de la misma evidencia reutiliza la ejecución, y una carga interrumpida continúa desde su último checkpoint confirmado. Una actualización de contenido, altas o bajas del origen exige una reconstrucción completa en una base de precarga aislada. El corte final se carga desde el snapshot congelado en una empresa nueva.

### Corte, aislamiento y retorno

La empresa permanece en estado `importing` hasta superar toda la conciliación y en `ready` hasta la aprobación del corte. Ambos estados quedan fuera del API y WebSockets operativos, con protección adicional de escritura mediante triggers PostgreSQL. Los datos migrados generan auditoría histórica sin emitir eventos operativos, correos ni webhooks. Los usuarios recuperados con acceso completo de Manager se crean inactivos, sin contraseña utilizable, para activación y credenciales nuevas. El administrador permite descargar los archivos de forma privada y comprobar su SHA-256.

Con la aprobación contable y operativa registrada, Manager congelado, respaldo de PostgreSQL verificado y cierre de integraciones externas:

```bash
uv run --no-sync python manage.py legacy_activate --business-id <uuid-destino> \
    --actor <superusuario> --approval-reference <referencia-aprobacion>

# Congelación de ExoticManager ante la necesidad de retorno
uv run --no-sync python manage.py legacy_freeze --business-id <uuid-destino> \
    --actor <superusuario> --reason "Referencia interna del incidente"
```

La activación vuelve a ejecutar la conciliación. Las entregas de webhooks siguen pausadas hasta la configuración expresamente aprobada. Ante un retorno, primero detenga las escrituras externas y espere que las entregas en tránsito finalicen. Conserve ambos respaldos y la auditoría. Antes de la primera escritura nueva en ExoticManager puede reabrirse el Manager congelado. Después de ella se requiere identificar, aplicar y conciliar las operaciones nuevas antes de reabrir Manager.

El ETL bloquea las clases, relaciones, variantes contables o permisos para los que falta una equivalencia completa. La matriz y los resultados del ensayo están en [VERIFICACION_FASE_5.md](VERIFICACION_FASE_5.md). La aprobación operativa de una empresa real requiere su respaldo autorizado, la revisión de cobertura y la conciliación de ese respaldo.

## Fase 6 — Estabilización y entrega del MVP

El [runbook de staging](infra/RUNBOOK_STAGING.md) explica el despliegue reproducible con HTTPS, dos procesos ASGI, worker de eventos, PostgreSQL y Redis. Incluye los comandos de carga concurrente, aceptación técnica por rol, verificación de accesibilidad, interrupción y recuperación de dependencias, respaldo y restauración aislada con controles contables.

Los scripts se encuentran en `scripts/qualification/`. Los resultados de la calificación local están descritos en el [informe de la fase 6](VERIFICACION_FASE_6.md). Los archivos de entorno, respaldos y certificados utilizados para la ejecución son privados y se conservan bajo `var/`.


## Fase 7 — ciclo comercial P1

Las cotizaciones de compra y venta se emiten y pueden vincularse a órdenes o facturas. Las órdenes de venta funcionan con el mismo cálculo de moneda, impuestos, descuentos y retenciones de las órdenes de compra. El detalle presenta documentos vinculados, facturación pendiente y acceso a la siguiente etapa. El resumen incluye una cola comercial con filtros por estado y permisos.

Rutas disponibles por empresa:

| Ruta | Operación |
| --- | --- |
| `sales_quotes/`, `purchase_quotes/` | Cotizaciones, edición de borradores, `issue/`, `cancel/` |
| `sales_orders/`, `purchase_orders/` | Órdenes emitidas, cantidades facturadas y pendientes |
| `sales_invoices/`, `purchase_invoices/` | Facturas vinculadas a órdenes y sus líneas; cotización directa opcional |
| `commercial_work/` | Recuentos exactos de flujo por módulo autorizado |
| `attachments/` | Listado, carga multipart de archivos de hasta 4 MiB y descarga desde `{id}/download/` |

Los listados aceptan `workflow=unconverted` para cotizaciones vigentes sin documentos vinculados y `workflow=open` para órdenes emitidas pendientes de facturar. Los filtros `quote_id`, `sales_order_id` y `purchase_order_id` se aplican a los recursos correspondientes. La selección de catálogos grandes admite búsqueda directa y exacta por identificador. Las claves JSON se mantienen en `snake_case`.

Los adjuntos se cargan desde el registro comercial, conservan su SHA-256 y solo se descargan si el usuario tiene acceso al módulo de adjuntos y al documento vinculado. Los soportes provenientes de la migración se preservan. Las nuevas cargas idénticas en el mismo documento se deduplican y se pueden retirar con `If-Match`.

```bash
uv run --no-sync python manage.py verify_ledger
uv run --no-sync python manage.py verify_trade
uv run --no-sync python manage.py verify_reports
uv run --no-sync python manage.py verify_attachments
uv run --no-sync python scripts/legacy_export/pilot.py var/pilot-p1 --commercial-p1
```

El [informe de avance de la fase 7](VERIFICACION_FASE_7.md) describe la prueba de paridad de la empresa histórica, la revisión de usabilidad y el alcance restante.

### Fase 7 — logística física

El módulo **Almacenes y existencias** consulta cantidades físicas a una fecha y permite recorrer el historial hasta el documento de origen. Se habilitan las apps independientes de recepciones de mercancía, entregas y traslados entre almacenes. Las órdenes con productos de inventario muestran cantidades pendientes de facturar y pendientes de recibir o entregar de forma independiente. Desde la orden se puede iniciar un borrador con los productos pendientes.

| Ruta relativa a la empresa | Operación |
| --- | --- |
| `inventory_locations/` | Catálogo y búsqueda por `code` exacto |
| `inventory_locations/{id}/stock/` | Existencias físicas, filtros `as_of` y `item_code` exacto |
| `inventory_locations/{id}/movements/` | Entradas, salidas y reversos históricos con referencia del documento autorizado |
| `goods_receipts/`, `delivery_notes/` | Borradores, referencias exactas, filtro opcional `order_id` |
| `inventory_transfers/` | Traslados entre dos almacenes |
| `{resource}/{id}/confirm/`, `{resource}/{id}/reverse/` | Confirmación y reversión de movimientos con `If-Match`; el reverso recibe `effective_date` |

Los documentos físicos requieren una referencia única dentro de cada empresa y tipo, cantidades decimales en cadenas, almacenes activos y período abierto al confirmar. El servicio serializa escrituras por empresa y PostgreSQL garantiza la consistencia al terminar la transacción. Un traslado registra dos movimientos opuestos; revertir registra los movimientos compensatorios en la fecha seleccionada. Una orden con mercancía confirmada requiere revertir los movimientos vinculados antes de cancelarse. Los cambios de cumplimiento publican el evento existente de cambio de estado de la orden.

El saldo consultado corresponde a unidades físicas. Las facturas de compra y venta registran cantidades propias y valor en el submayor de valoración. Al seleccionar un almacén de recepción o entrega simultánea, se contabiliza también el documento físico correspondiente en una única transacción. Las bajas combinan la salida física y el gasto de inventario mediante una transacción atómica. Se admiten el costo promedio móvil, FIFO con lotes trazables y el costo manual fechado con ajustes de valor explícitos. El ETL concilia compras, ventas, recepciones, entregas, bajas a gasto y traslados históricos compatibles con los tres métodos de valoración. Se conserva el bloqueo para movimientos y variantes pendientes de equivalencia.

```bash
uv run --no-sync python manage.py verify_stock
uv run --no-sync python manage.py verify_ledger
```

## Fase 9 — Guía de inicio y adopción

Al iniciar sesión por primera vez, una cuenta nueva recibe un recorrido guiado que permite elegir una empresa y conocer las pantallas a las que tiene acceso. El recorrido presenta navegación, búsqueda exacta, catálogos, ventas, compras, inventario físico, tesorería e informes disponibles según el rol. Cada paso abre una pantalla real y resalta el área correspondiente.

El botón **Guía** en la barra superior y en el selector de empresas permite abrir, retomar o repetir el recorrido. También es posible retroceder, omitirlo o continuar después. Las cuentas existentes con accesos previos pueden abrirlo desde el mismo botón. El recorrido enseña las funciones de consulta o edición y conserva su progreso personal entre sesiones.

| Ruta | Operación |
| --- | --- |
| `GET /api/v1/auth/onboarding/` | Consultar avance personal, versión de la guía y empresa seleccionada. |
| `PUT /api/v1/auth/onboarding/` | Registrar avance, pausa, omisión o finalización. Requiere una sesión autenticada y `If-Match` con la versión recibida. |

La app `onboarding` almacena el progreso personal en PostgreSQL por usuario y versión de la guía. Los pasos que dependen de una empresa se habilitan según sus permisos efectivos. La migración identifica las cuentas con inicio de sesión anterior y ofrece la guía a demanda. Los cambios del recorrido no generan movimientos contables.

Consulta el [informe de verificación de la fase 9](VERIFICACION_FASE_9.md).


### Fase 7 — Valoración, costo de ventas y bajas

En **Productos de inventario → Valoración** se consultan cantidad física, cantidad propia, costo medio de referencia y valor base por fecha y código de artículo exacto. El historial del producto enlaza las partidas con sus documentos de origen y asientos autorizados. Configure las cuentas de inventario, ventas y costo de ventas en el producto. El método de valoración original se preserva en el catálogo histórico; FIFO documenta las cantidades y costos consumidos de cada lote. El método manual permite registrar costos fechados y ajustes de valor desde el historial del producto.

En **Bajas de inventario** se crea y confirma el retiro de mercancía indicando un almacén, los productos, cantidades y cuenta de gasto. El sistema valida la existencia propia y física, registra el gasto según el método de valoración configurado y conserva los movimientos originales y sus reversos.

| Ruta relativa a la empresa | Operación |
| --- | --- |
| `inventory_items/valuation/` | Valoración a una fecha, filtro `item_code` exacto. |
| `inventory_items/{id}/cost_movements/` | Historial de cantidad propia y valor. |
| `inventory_write_offs/` | Borradores y listado de bajas por referencia exacta. |
| `inventory_write_offs/{id}/confirm/`, `/reverse/` | Confirmación y reversión de cantidades y costo mediante `If-Match`. |

```bash
uv run --no-sync python manage.py verify_inventory_valuation
uv run --no-sync python manage.py verify_stock
uv run --no-sync python manage.py verify_ledger
```

El [informe del incremento de valoración](VERIFICACION_FASE_7_VALORACION.md) documenta los controles y la comparación con los informes oficiales de ManagerServer.

### Fase 7 — Transferencias y conciliación bancaria

En **Tesorería → Transferencias entre cuentas** se seleccionan las cuentas de origen y destino, la fecha y los importes. Al contabilizar se genera un asiento balanceado con los movimientos de ambos bancos. Las transferencias en la misma moneda requieren importes idénticos. En divisas diferentes se aplican las tasas históricas configuradas y, si corresponde, se contabiliza una diferencia de cambio en la cuenta definida en Preferencias de empresa. Las transferencias admiten reversión con asiento compensatorio.

En **Tesorería → Conciliaciones bancarias** se registra el saldo de un extracto y su fecha de corte. Cada movimiento confirmado por el banco puede marcarse individualmente o por página. La selección se guarda y los extractos posteriores incorporan los movimientos ya conciliados. La interfaz muestra saldo contable, saldo conciliado, diferencia, depósitos pendientes y retiros pendientes. La confirmación requiere diferencia cero y conserva un snapshot de los movimientos. Para corregir una fecha protegida se revierte primero la conciliación más reciente afectada, conservando su histórico.

| Ruta relativa a la empresa | Operación |
| --- | --- |
| `inter_account_transfers/` | Borradores, consulta por `reference` exacta y estado. |
| `inter_account_transfers/{id}/post/`, `/reverse/` | Contabilización y reversión con `If-Match`. |
| `bank_reconciliations/` | Borradores de extractos por referencia y estado. |
| `bank_reconciliations/{id}/movements/` | Movimientos paginados y estado de compensación. |
| `bank_reconciliations/{id}/selection/` | Selección persistente por `posting_line_ids` e `is_cleared`, usando `If-Match`. |
| `bank_reconciliations/{id}/confirm/`, `/reverse/` | Confirmación por diferencia cero y reversión con motivo, usando `If-Match`. |

Las creaciones de ambas apps admiten `Idempotency-Key`. La búsqueda global admite la referencia exacta. Los importes monetarios se transmiten como cadenas decimales y los eventos confirmados actualizan las consultas de bancos y conciliaciones.

```bash
uv run --no-sync python manage.py verify_treasury
uv run --no-sync python manage.py verify_ledger
uv run --no-sync python manage.py verify_reports
```

El ETL reconstruye transferencias compatibles con las tasas contables del origen y extractos históricos conciliados a partir de la fecha de compensación efectiva de los movimientos. El exportador de Manager agrega `clear_date` a cada partida e informes oficiales específicos de tesorería. Los extractos con discrepancias, los movimientos ambiguos y las diferencias de conversión permanecen sujetos a resolución antes del corte. El [informe de tesorería](VERIFICACION_FASE_7_TESORERIA.md) describe la validación y los límites de migración.

### Fase 7 — Notas de crédito y débito

En Ventas, **Notas de crédito** reduce la cartera del cliente y revierte los ingresos e impuestos correspondientes. En Compras, **Notas de débito** reduce la deuda con el proveedor y revierte las cuentas de compra e impuestos. Ambas apps admiten notas vinculadas a facturas contabilizadas y notas independientes que crean un saldo a favor. Desde una factura se puede iniciar una nota con el tercero y moneda precargados.

La contabilización aplica el importe posible a la factura vinculada, conservando su valor histórico en moneda base. El excedente queda disponible como crédito. Desde la nota se puede aplicar posteriormente ese saldo a otra factura del mismo tercero o realizar una devolución bancaria, con importes explícitos cuando las monedas difieren. Las diferencias de cambio se contabilizan en la cuenta configurada. Las aplicaciones dentro de la misma cuenta y por igual valor base se conservan como movimientos de cartera. Los movimientos con efecto monetario generan un asiento. El libro mayor y la cartera histórica reconocen tanto la aplicación como los reversos en sus fechas respectivas.

| Ruta relativa a la empresa | Operación |
| --- | --- |
| `credit_notes/`, `debit_notes/` | Borradores, consulta por referencia exacta, tercero, estado, fecha y factura. |
| `{resource}/{id}/post/`, `/reverse/` | Contabilizar y revertir la nota con `If-Match`. |
| `{resource}/{id}/applications/` | Historial paginado de las aplicaciones y devoluciones. |
| `{resource}/{id}/apply_credit/` | Aplicar saldo o devolverlo a banco, eligiendo exactamente una factura o banco, fecha, importe de origen y destino. |
| `{resource}/{id}/reverse_application/` | Revertir la aplicación mediante ID, fecha y motivo. |

Las notas incluyen ajustes monetarios y devoluciones de mercancía referidas a una línea original de factura, con costo, cantidad física opcional y trazabilidad contable. El ETL reconstruye las notas compatibles y contrasta todas las partidas y el saldo documental oficial. Las diferencias por variantes históricas de inventario o asignación automática se conservan como incidencias de cobertura hasta su resolución.

```bash
uv run --no-sync python manage.py verify_notes
uv run --no-sync python manage.py verify_ledger
uv run --no-sync python manage.py verify_reports
```

Consultar el [informe de notas de crédito y débito](VERIFICACION_FASE_7_NOTAS.md).

### Proyectos

[Verificación de proyectos y presupuestos](VERIFICACION_FASE_7_PROYECTOS.md). Se admite la imputación contable por línea, presupuesto por período, consulta de rentabilidad con comparación presupuestaria y migración conciliada con los informes originales.

### Copias y recuperación

[Verificación de copias y restauración](VERIFICACION_FASE_7_COPIAS.md). El administrador puede generar copias PostgreSQL, comprobar y descargar el archivo, y recuperar en una base aislada con verificación contable.

### Plantillas y correo operativo

[Verificación de plantillas, PDF y correo](VERIFICACION_FASE_7_CORREO_PLANTILLAS.md). Presentación configurable con pies ordenados, descarga PDF, correspondencia con vista previa y envío por trabajador SMTP, además de la migración de plantillas y pies de ManagerServer.

### Reglas bancarias

[Verificación de reglas bancarias y extractos](VERIFICACION_FASE_7_REGLAS_BANCARIAS.md). Importación CSV, condiciones por texto y monto, imputaciones distribuidas, generación de borradores y conciliación con ManagerServer.

### Campos personalizados ampliados

[Verificación de campos personalizados](VERIFICACION_FASE_7_CAMPOS_PERSONALIZADOS.md). Campos por registro y partida, visualización, bloqueo manual, conservación en edición y conversión, PDF y migración histórica.

## Fase 8 — Activos fijos e intangibles

Los módulos Activos fijos, Activos intangibles, Depreciaciones y Amortizaciones ofrecen registro, adquisiciones, bajas, asiento periódico y consulta de costo, acumulación y valor en libros. Las adquisiciones y bajas disponen de sus propias pestañas. Las partidas periódicas pueden calcular una sugerencia fechada o introducir un importe explícito.

Rutas principales `fixed_assets/`, `intangible_assets/`, `depreciation_entries/` y `amortization_entries/`. Adquisiciones y bajas se registran en `fixed_assets/acquisitions/`, `fixed_assets/disposals/` y sus equivalentes intangibles. Contabilización y reversión utilizan las versiones de documento.

Pruebas, conciliación con ManagerServer y limitaciones históricas en [VERIFICACION_FASE_8_ACTIVOS.md](VERIFICACION_FASE_8_ACTIVOS.md).

### Empleados, nómina y reclamaciones de gastos

En Personal se pueden registrar empleados, conceptos de nómina, nóminas y pagos, así como acreedores de gastos, reclamaciones y reembolsos. Los saldos se consultan en los catálogos. Las partidas admiten división y proyecto; las reclamaciones admiten impuestos vigentes.

Las rutas parten de `employees/`, `employees/payments/`, `payslips/`, `payslips/items/`, `expense_claims/`, `expense_claims/payers/` y `expense_claims/reimbursements/`. Las operaciones utilizan versiones de documento, contabilización y reversión. Véase [VERIFICACION_FASE_8_NOMINA_GASTOS.md](VERIFICACION_FASE_8_NOMINA_GASTOS.md).

### Inversiones, cuentas de capital y especiales

Las inversiones incluyen adquisición, venta, valoración y consulta fechada de unidades y valor en libros. Las cuentas de capital permiten clasificar aportes o retiros por subcuenta, mientras que las especiales registran movimientos de activo, pasivo o patrimonio con moneda y contrapartida.

Rutas `investments/`, `investments/transactions/`, `investments/valuations/`, `capital_accounts/`, `capital_accounts/subaccounts/`, `capital_accounts/transactions/`, `special_accounts/` y `special_accounts/transactions/`. Consulte [VERIFICACION_FASE_8_SUBMAYORES.md](VERIFICACION_FASE_8_SUBMAYORES.md).

### Recargos por mora, tiempo facturable y retenciones

Los recargos modifican el saldo de la factura original y se pueden cobrar y revertir. El tiempo facturable reconoce el devengo y permite su liquidación mediante una factura o baja. Los certificados reclasifican la retención pendiente del cliente con validación del saldo. Las rutas son `late_payment_fees/`, `billable_time/`, `billable_time/settlements/` y `withholding_tax_receipts/`. Véase [VERIFICACION_FASE_8_SERVICIOS.md](VERIFICACION_FASE_8_SERVICIOS.md).

## Fase 8 — Administración y recurrencias

Las carpetas agrupan registros y adjuntos. Las solicitudes de soporte documentan conversaciones y resolución. Los portales ofrecen acceso privado a documentos de un cliente. Las recurrencias crean borradores por intervalo y las extensiones administran enlaces HTTPS y configuración declarativa. Véase [VERIFICACION_FASE_8_ADMINISTRACION.md](VERIFICACION_FASE_8_ADMINISTRACION.md).

## Fase 8 — Kits y producción

Los kits agregan su precio y componentes a los documentos de venta. Las órdenes de producción registran el consumo de materias primas, la absorción de costos y la entrada de productos terminados. Véase [VERIFICACION_FASE_8_PRODUCCION.md](VERIFICACION_FASE_8_PRODUCCION.md).

### Apertura histórica y costos de adquisición

Se pueden registrar saldos iniciales de inventario por almacén, vincular recepciones y entregas independientes a facturas y distribuir fletes y otros cargos de adquisición en facturas de compra. Véase [VERIFICACION_FASE_8_INVENTARIO_HISTORICO.md](VERIFICACION_FASE_8_INVENTARIO_HISTORICO.md). La [migración de aperturas y bajas históricas de activos](VERIFICACION_FASE_8_DISPOSICIONES.md) conserva los valores contables y las fechas originales.

### Apertura de submayores, valoración histórica y metadatos

La importación conserva las dimensiones de empleados, inversiones, capital y cuentas especiales, incluidas tasas de cambio iniciales y variaciones de valoración de inversiones. Consulte [VERIFICACION_FASE_8_APERTURAS_VALORACIONES.md](VERIFICACION_FASE_8_APERTURAS_VALORACIONES.md). Los [campos personalizados especializados](VERIFICACION_FASE_8_CAMPOS_ESPECIALIZADOS.md) se pueden consultar y editar desde los catálogos, documentos y partidas compatibles.
