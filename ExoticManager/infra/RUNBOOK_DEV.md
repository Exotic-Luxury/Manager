# Runbook de desarrollo local de ExoticManager

Abre [ExoticManager](http://127.0.0.1:8010/) cuando Django y Vite estén activos. El entorno está listo cuando puedes entrar en una empresa, ves **En vivo** y un cambio de CSS se refleja sin recargar la página.

Los comandos usan Bash y parten de `ExoticManager/`. Desde la raíz del repositorio ejecuta `cd ExoticManager` en cada terminal. Docker Compose ejecuta PostgreSQL y Redis. Django, Vite y los procesos de trabajo se ejecutan en el equipo local.

## 1. Preparar el entorno por primera vez

Comprueba que Docker esté activo y que tengas Docker Compose, `uv`, Node.js y npm. El proyecto fija Python 3.13 en [`.python-version`](../.python-version). El frontend admite Node.js 22.12 o posterior de la rama 22, o Node.js 24 en adelante.

Si `uv` está instalado en `.venv/bin/uv`, añade ese directorio al `PATH` de cada terminal que lo necesite. Para una instalación nueva, instala `uv` fuera del entorno del proyecto. [Guía de instalación de uv](https://docs.astral.sh/uv/getting-started/installation/)

```bash
docker info --format '{{.ServerVersion}}'
docker compose version
if [ -x .venv/bin/uv ] && ! command -v uv >/dev/null; then
  export PATH="$PWD/.venv/bin:$PATH"
fi
uv --version
node --version
npm --version
```

Crea `.env` a partir de la plantilla solo si falta. Mantén los valores locales de [`.env.example`](../.env.example) para usar los puertos de este runbook. Si ya tienes un archivo, revisa que apunte a tu entorno de desarrollo antes de aplicar migraciones.

```bash
if [ ! -f .env ]; then
  cp .env.example .env
fi
if [ ! -e .venv ] && [ ! -L .venv ]; then
  uv sync --locked --inexact
fi
npm --prefix frontend ci
```

**Si ya tienes `.venv`**, el bloque omite la sincronización. Los comandos de ejecución usan `uv run --no-sync` para reutilizar los paquetes instalados. Comprueba qué intérprete se utilizará antes de arrancar.

```bash
.venv/bin/python --version
uv run --no-sync python -c 'import sys, django; print(sys.prefix, django.get_version())'
```

El resultado debe mostrar la ruta de `.venv` y la versión de Django. Si cambió `uv.lock` o falta una dependencia, inspecciona primero las operaciones propuestas.

```bash
uv sync --locked --inexact --dry-run
```

Solo si necesitas aplicar los cambios y has revisado la salida, ejecuta `uv sync --locked --inexact`. La opción `--locked` protege el archivo de bloqueo. `--inexact` conserva los paquetes adicionales compatibles, pero puede sustituir versiones en conflicto. Una sincronización exacta puede desinstalar incluso `uv` si está dentro de `.venv`. [Comportamiento de la sincronización de uv](https://docs.astral.sh/uv/concepts/projects/sync/#handling-of-extraneous-packages)

**Usa `--env-file .env` en los comandos de Django y Compose.** Django lee variables del entorno y, sin `POSTGRES_PORT`, intenta conectar al puerto `5432`. Compose publica PostgreSQL en `55432`. Cargar el archivo explícitamente evita que Django se conecte a otra instalación de PostgreSQL.

## 2. Iniciar PostgreSQL y Redis

Ejecuta este bloque al iniciar una sesión de desarrollo. `--wait` espera a que los dos servicios estén saludables. `migrate` aplica las migraciones pendientes y puede tardar en una base vacía.

```bash
docker compose --env-file .env -f infra/compose.yaml up -d --wait postgres redis
docker compose --env-file .env -f infra/compose.yaml ps
uv run --no-sync --env-file .env python manage.py migrate --noinput
uv run --no-sync --env-file .env python manage.py check
```

| Servicio | Dirección local | Resultado esperado |
| --- | --- | --- |
| PostgreSQL 17 | `127.0.0.1:55432` | `healthy` en Compose |
| Redis 7.4 | `127.0.0.1:56379` | `healthy` en Compose |
| Django con Daphne | `http://127.0.0.1:8010/` | Inicio de sesión, API y WebSocket |
| Vite | `http://127.0.0.1:5178/static/vite/` | Recursos de React y recarga en caliente |

## 3. Crear el acceso inicial

Si ya tienes usuario y empresa, continúa con el [arranque de la aplicación](#4-iniciar-la-aplicación). En una base nueva puedes usar una de estas dos opciones.

**Empresa de demostración.** Carga los registros sintéticos y crea el usuario `exotic_demo`. Elige una contraseña de al menos 12 caracteres. Al repetir el comando se actualizan los registros de la muestra y la contraseña de esa cuenta.

```bash
read -rsp 'Contraseña de demostración: ' EXOTIC_DEMO_PASSWORD
echo
export EXOTIC_DEMO_PASSWORD
uv run --no-sync --env-file .env python manage.py seed_reference_demo --snapshot tests/fixtures/reference_sample.json
unset EXOTIC_DEMO_PASSWORD
```

**Empresa propia.** Crea un superusuario y, después de iniciar la aplicación, entra en **Empresas → Nueva empresa**. Indica el nombre y la moneda base, por ejemplo `COP`. Para administrar usuarios, membresías y módulos, abre [Django Admin](http://127.0.0.1:8010/admin/).

```bash
uv run --no-sync --env-file .env python manage.py createsuperuser
```

Antes de registrar movimientos contables, configura los grupos y las cuentas, las monedas y tasas que correspondan y un período abierto. La muestra de referencia sirve para comprobar búsquedas de registros.

## 4. Iniciar la aplicación

Deja cada proceso activo en su propia terminal. Usa las dos primeras para desarrollar la interfaz y la tercera cuando trabajes con entregas de webhooks o transacciones recurrentes.

**Terminal 1 · Vite y React**

```bash
npm --prefix frontend run dev
```

**Terminal 2 · Django, API y WebSocket**

```bash
VITE_DEV=1 uv run --no-sync --env-file .env python manage.py runserver 127.0.0.1:8010
```

**Terminal 3 · Procesamiento en segundo plano**

```bash
uv run --no-sync --env-file .env python manage.py dispatch_events
```

Abre [http://127.0.0.1:8010/](http://127.0.0.1:8010/). Django entrega la página y la sesión. Vite sirve los módulos de React y actualiza los estilos al guardar. La aplicación usa el mismo origen de Django para la API y el WebSocket.

## 5. Comprobar que funciona

En otra terminal ejecuta las siguientes comprobaciones. Los tres comandos deben responder con HTTP 200.

```bash
curl -fsS http://127.0.0.1:8010/health/live/
curl -fsS http://127.0.0.1:8010/health/ready/
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5178/static/vite/@vite/client
```

- `health/live/` devuelve `{"status":"ok"}` cuando Django responde.
- `health/ready/` devuelve `{"status":"ok","database":"postgresql","redis":"ok"}` cuando Django puede acceder a ambos servicios. Un HTTP 503 identifica una dependencia indisponible.
- El cliente de Vite devuelve `200` en modo de desarrollo.

Con la empresa de demostración, inicia sesión como `exotic_demo`, elige **Omitir guía** si aparece el recorrido inicial y abre **ExoticManager · Piloto**. Comprueba el indicador **En vivo** y busca `INV-001` o `FV-001` en la barra superior. La búsqueda distingue mayúsculas y espacios.

Para comprobar la recarga en caliente, cambia temporalmente un valor de [`frontend/src/shared/theme.css`](../frontend/src/shared/theme.css), guarda y verifica que el navegador refleje el cambio sin recargar. Restablece el valor al terminar.

## 6. Validar cambios

Con PostgreSQL y Redis activos, ejecuta los controles de los componentes que hayas modificado.

```bash
uv run --no-sync --env-file .env python manage.py makemigrations --check --dry-run
uv run --no-sync --env-file .env ruff check apps config tests manage.py
uv run --no-sync --env-file .env mypy apps config manage.py
npm --prefix frontend run typecheck
```

Para revisar también los scripts auxiliares, ejecuta `uv run --no-sync --env-file .env ruff check .`. En la revisión del 28 de diciembre de 2026, los 101 hallazgos del análisis completo correspondían a `scripts/legacy_export/`.

**Pruebas de Django.** Selecciona explícitamente `config.settings.test` porque la plantilla de `.env` establece los ajustes locales. Pytest utiliza la base `test_exoticmanager` y el prefijo Redis `exoticmanager_test`.

```bash
DJANGO_SETTINGS_MODULE=config.settings.test uv run --no-sync --env-file .env pytest -q
```

**Pruebas de navegador.** Mantén la aplicación activa en `8010` y usa la empresa piloto. Antes del primer recorrido, inicia sesión y omite o completa la guía de bienvenida. Las pruebas acceden directamente a la empresa. El escenario de plataforma crea, modifica y elimina un cliente de prueba.

```bash
npm --prefix frontend exec -- playwright install chromium
read -rsp 'Contraseña de exotic_demo: ' EXOTIC_DEMO_PASSWORD
echo
export EXOTIC_DEMO_PASSWORD
npm --prefix frontend run test:e2e -- platform.spec.ts -g 'login, empresa'
npm --prefix frontend run test:e2e -- accessibility.spec.ts
unset EXOTIC_DEMO_PASSWORD
```

El primer comando de Playwright instala Chromium. El segundo recorrido comprueba accesibilidad, navegación por teclado y tamaños móviles. Si una vista tarda en cargar, ejecuta Playwright por separado de las pruebas de Django. Si el fallo persiste, revisa `frontend/test-results/`. Para las pruebas que requieren una segunda instancia o cuentas específicas, consulta [la configuración de Playwright](../frontend/playwright.config.ts) y [los escenarios E2E](../frontend/e2e/).

**Cambios en la API.** Si cambiaste un contrato, regenera los tipos de TypeScript y revisa el diff antes de confirmar los cambios.

```bash
mkdir -p var
uv run --no-sync --env-file .env python manage.py spectacular --file var/openapi.yaml --validate --fail-on-warn
npm --prefix frontend run api:types
npm --prefix frontend run typecheck
```

## 7. Ejecutar la versión compilada en local

Para verificar el empaquetado, detén Django y Vite con `Ctrl+C` y ejecuta el siguiente bloque. La compilación genera `static_build/manifest.json` y Django publica los recursos en `staticfiles/`. Abre la misma dirección en el puerto `8010`.

```bash
npm --prefix frontend run build
uv run --no-sync --env-file .env python manage.py collectstatic --noinput
VITE_DEV=0 uv run --no-sync --env-file .env python manage.py runserver 127.0.0.1:8010
```

Al cambiar el frontend en este modo, vuelve a compilar y reinicia Django. Para recuperar la recarga en caliente, sigue el [paso 4](#4-iniciar-la-aplicación).

## 8. Diagnóstico y recuperación

| Síntoma | Comprobación y acción |
| --- | --- |
| Django intenta conectarse a `5432` o informa que el rol `exoticmanager` no existe | Verifica `POSTGRES_PORT=55432` en `.env` y usa `uv run --no-sync --env-file .env`. Si la terminal ya exporta `POSTGRES_PORT`, corrige ese valor antes de continuar. |
| `uv` desapareció tras sincronizar | Comprueba si existe `.venv/bin/uv`. Si falta, instala la herramienta fuera de `.venv` según la [guía de uv](https://docs.astral.sh/uv/getting-started/installation/). Para recuperar paquetes adicionales, usa el inventario o los requisitos del entorno anterior. `uv.lock` solo registra las dependencias del proyecto. |
| `health/ready/` devuelve 503 | Ejecuta `docker compose --env-file .env -f infra/compose.yaml ps` y consulta los registros de los servicios. Repite el paso 2 cuando estén saludables. |
| El navegador muestra una página vacía o falla `@vite/client` | Confirma que Vite responde en `5178` y que Django usa `VITE_DEV=1`. Si estás probando la compilación, revisa el manifiesto y sigue el paso 7. |
| Aparece **Sin conexión en vivo** | Comprueba Redis y la pestaña **Red → WS** del navegador. La conexión de la empresa usa `/ws/businesses/<id>/events/`. Abre la aplicación desde `127.0.0.1:8010` para usar un origen permitido. |
| La guía bloquea una prueba de navegador | Entra con la misma cuenta de prueba, selecciona **Omitir guía** y vuelve a ejecutar el escenario. |
| Un puerto está ocupado | En Linux, identifica el proceso con `ss -ltnp`. Si eliges otro puerto de PostgreSQL, actualiza `POSTGRES_PORT`. Para Redis, ajusta tanto `REDIS_PORT` como el puerto en `REDIS_URL`. Reinicia los servicios y Django. |

Para revisar los últimos mensajes de PostgreSQL y Redis, ejecuta lo siguiente.

```bash
docker compose --env-file .env -f infra/compose.yaml logs --tail=80 postgres redis
docker compose --env-file .env -f infra/compose.yaml exec -T redis redis-cli ping
```

Redis debe responder `PONG`. Django, Vite y el procesador de eventos muestran sus mensajes en las terminales donde los iniciaste.

## 9. Detener y reanudar

Detén los procesos de las terminales con `Ctrl+C` y luego detén los servicios de Compose.

```bash
docker compose --env-file .env -f infra/compose.yaml stop postgres redis
```

Los datos de PostgreSQL se conservan en el volumen `postgres_data`. Para reanudar, ejecuta los pasos 2 y 4. Si cambió `uv.lock`, revisa la simulación del paso 1 antes de actualizar Python. Si cambió `frontend/package-lock.json`, ejecuta `npm --prefix frontend ci`.
