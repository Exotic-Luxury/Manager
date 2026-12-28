# Operación del MVP en staging

El entorno de calificación reproduce los settings de producción y separa sus datos y red de la instalación local. El gateway Nginx termina HTTPS. Dos procesos Daphne sirven Django/DRF y WebSocket, un worker independiente atiende el outbox, PostgreSQL 17 conserva los datos y Redis 7.4 transmite notificaciones. Los puertos de ambas réplicas quedan publicados únicamente en loopback para pruebas de comunicación entre procesos.

## Preparación y arranque

Ejecutar desde `ExoticManager/` con Docker Compose, Python 3.12+ y OpenSSL. Para crear un staging vacío de calificación con usuarios sintéticos, receptor de webhook HTTPS controlado y certificados locales de 30 días:

```bash
umask 077
python scripts/qualification/init_staging.py --directory var/staging --qualification
export STAGING_ENV_FILE="$PWD/var/staging/staging.env"
docker compose --env-file "$STAGING_ENV_FILE" \
  -f infra/compose.staging.yaml -f infra/compose.qualification.yaml up -d --build --wait
```

En el staging de negocio, omitir `--qualification` y el archivo Compose suplementario al crear el entorno. Usar certificados de la organización en el directorio TLS y suministrar los destinos autorizados de webhook y orígenes CSRF de ese entorno. Los secretos se guardan en el gestor de secretos de la organización o en el archivo de entorno restringido del host. Mantener la clave de cifrado de webhooks disponible durante una restauración.

El contenedor de migración ejecuta `check --deploy --fail-level WARNING`, aplica las migraciones y publica los estáticos antes de iniciar las réplicas. Los procesos de aplicación ejecutan como usuario sin privilegios. El pool PostgreSQL tiene un máximo predeterminado de 24 conexiones por proceso y se ajusta con `POSTGRES_POOL_MAX_SIZE` según el límite de conexiones de la base y el número de procesos.

```bash
curl --cacert var/staging/tls/ca.crt https://127.0.0.1:8443/health/ready/
curl --cacert var/staging/tls/ca.crt https://127.0.0.1:8443/health/live/
docker compose --env-file "$STAGING_ENV_FILE" -f infra/compose.staging.yaml ps
```

El navegador puede confiar en la CA pública de staging mediante el almacén de certificados local. La clave privada de la CA permanece en el host. `/health/ready/` comprueba PostgreSQL y Redis, `/health/live/` identifica si el proceso web responde y el healthcheck del worker consulta la antigüedad de su heartbeat. Las métricas internas en `/metrics/` requieren un superusuario o el token de observabilidad.

## Calificación técnica reproducible

El siguiente ensayo carga datos sintéticos únicamente en la base de staging vacía. La calificación utiliza la instalación real de Django, endpoints de negocio y PostgreSQL.

```bash
docker cp tests/fixtures/reference_sample.json exoticmanager-staging-web1-1:/tmp/reference_sample.json
docker exec -i exoticmanager-staging-web1-1 python - \
  --database exoticmanager_staging --reference /tmp/reference_sample.json \
  < scripts/qualification/seed.py > var/staging/seed.log
tail -n 1 var/staging/seed.log > var/staging/seed.json
set -a
. "$STAGING_ENV_FILE"
set +a
uv sync --locked
uv run python scripts/qualification/load.py \
  --url https://127.0.0.1:8443 --ca var/staging/tls/ca.crt \
  --seed var/staging/seed.json --iterations 40 --output var/staging/load.json
uv run python scripts/qualification/uat.py \
  --url https://127.0.0.1:8443 --ca var/staging/tls/ca.crt \
  --seed var/staging/seed.json --output var/staging/uat.json
```

Para cargar la empresa histórica de ensayo y obtener sus puntos de corte conciliados:

```bash
docker cp tests/fixtures/legacy_pilot exoticmanager-staging-web1-1:/tmp/legacy_pilot
docker exec exoticmanager-staging-web1-1 python manage.py legacy_validate --source /tmp/legacy_pilot
docker exec exoticmanager-staging-web1-1 python manage.py legacy_import --source /tmp/legacy_pilot \
  --business-id 369a4b09-e853-4a47-90af-6d802edbfb81 --actor phase6_admin
docker exec exoticmanager-staging-web1-1 python manage.py legacy_reconcile \
  --business-id 369a4b09-e853-4a47-90af-6d802edbfb81
```

Las pruebas de navegador usan las réplicas individuales para demostrar la comunicación distribuida. El receptor de webhook se vincula a la dirección del gateway del host, con HTTPS verificado por el worker mediante la CA montada en el archivo Compose de calificación.

```bash
export EXOTIC_DEMO_PASSWORD="$QUALIFICATION_PASSWORD"
export E2E_BASE_URL=https://127.0.0.1:8444
export E2E_SECOND_BASE_URL=https://127.0.0.1:8445
export E2E_LOCAL_TLS=1
export E2E_WEBHOOK_TLS_KEY="$PWD/var/staging/tls/server.key"
export E2E_WEBHOOK_TLS_CERT="$PWD/var/staging/tls/server.crt"
export E2E_WEBHOOK_LISTEN="$(docker network inspect bridge --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}')"
export E2E_WEBHOOK_PORT=8449
export E2E_WEBHOOK_URL=https://host.docker.internal:8449/hook
npm --prefix frontend ci
cd frontend
npx playwright install chromium
npm run test:e2e
cd ..
```

## Recuperación de dependencias y respaldo

Realizar estas pruebas en staging y con las otras cargas detenidas. El ensayo de fallos detiene una réplica ASGI y comprueba lecturas a través de la otra, interrumpe deliberadamente Redis y PostgreSQL, confirma la persistencia de un evento durante una caída, y mata el worker tras alcanzar el receptor HTTPS; espera al vencimiento de la concesión y verifica que el mismo evento se entrega con firma válida.

```bash
uv run python scripts/qualification/faults.py --env "$STAGING_ENV_FILE" \
  --url https://127.0.0.1:8443 --ca var/staging/tls/ca.crt --seed var/staging/seed.json \
  --listen "$E2E_WEBHOOK_LISTEN" --cert var/staging/tls/server.crt \
  --key var/staging/tls/server.key --output var/staging/faults.json
```

El ensayo de respaldo detiene las réplicas y el worker para fijar el punto de corte, genera un archivo PostgreSQL en formato custom, calcula SHA-256, restaura en una base nueva y compara recuentos y huellas SHA-256 del contenido de todas las tablas y secuencias. Verifica después contabilidad, tesorería, informes y conciliación histórica en ambas bases. Reactiva automáticamente los servicios de origen; la base restaurada queda disponible para inspección.

```bash
uv run python scripts/qualification/recovery.py --env "$STAGING_ENV_FILE" --qualification \
  --target exoticmanager_staging_restore_001 --backup var/staging/snapshot-001.dump \
  --business-id 369a4b09-e853-4a47-90af-6d802edbfb81 --output var/staging/recovery.json
```

Para una copia de operación sin detener escritores, PostgreSQL ofrece una captura consistente con `pg_dump`. Programar su ejecución, cifrar y almacenar el archivo en un destino independiente con política de retención, conservar los secretos necesarios para descifrar webhooks, vigilar fallos y ensayar regularmente la restauración en una base nueva. En un despliegue de producción, configurar archivado WAL/PITR y determinar RPO/RTO con el tamaño y condiciones reales del entorno. El comando de restauración usa `--exit-on-error`; una restauración fallida queda aislada en su base de ensayo y se revisa antes de repetir con un identificador nuevo.

## Promoción y aceptación de negocio

- Validar la revisión de código, el lock de dependencias, la imagen, migraciones y pruebas en CI.
- Guardar resultados de carga, capturas de accesibilidad, comprobaciones de permisos y conciliación; realizar un ensayo de restauración con la imagen candidata.
- Confirmar con contabilidad los módulos P0 que usa la empresa real, la conciliación histórica por periodo y moneda, impuestos, cartera, bancos y adjuntos.
- Aprobar con responsables de negocio los flujos de alta, compra, venta, pago, recibo y reverso, y registrar los resultados y el acta de corte.
- Congelar ManagerServer en la ventana acordada, preservar su snapshot original, conciliar el último snapshot y ejecutar `legacy_activate` solo con referencia de aprobación autorizada.
- Mantener pausadas las entregas históricas de webhooks hasta aceptar la configuración de receptores y credenciales.
- Tras el corte, verificar salud, balances de diario, cartera, outbox y errores durante el período de estabilización. En caso de una incidencia crítica, suspender escrituras, conservar evidencia y ejecutar el procedimiento de reversión acordado por contabilidad y operaciones.

El entorno de calificación puede reiniciarse usando el mismo archivo de entorno y volúmenes; antes de una nueva carga de datos sintéticos, preparar otra base vacía. Los respaldos, certificados privados, trazas y resultados se almacenan en `var/` fuera del repositorio.
