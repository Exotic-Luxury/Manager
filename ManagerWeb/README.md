# ManagerWeb

Frontend contable con Nuxt 4, Nuxt UI 4 y TypeScript. Utiliza ManagerServer mediante HTTP y mantiene la aplicación original disponible en el mismo origen.

## Desarrollo local

Requisitos de la versión fijada: SDK de .NET 10, Node.js 22.22.3 o superior dentro de la rama 22 (o las versiones compatibles en `package.json`) y npm 9.5 o superior. El archivo `.nvmrc` indica la versión de Node utilizada en desarrollo.

Desde la raíz del repositorio, inicia un ManagerServer aislado con una carpeta de datos de prueba.

```bash
dotnet build ManagerServer/ManagerServer.csproj
manager_test_data=$(mktemp -d)
dotnet run --project ManagerServer/ManagerServer.csproj --no-build --no-launch-profile -- \
  --urls http://127.0.0.1:5100 --edition=desktop --path "$manager_test_data"
```

En otra terminal, instala las dependencias y arranca ManagerWeb.

```bash
cd ManagerWeb
npm ci
MANAGER_BACKEND_URL=http://127.0.0.1:5100 npm run dev
```

Abre [ManagerWeb](http://127.0.0.1:3100/app/). El acceso al [Manager original](http://127.0.0.1:3100/) permite crear una empresa o importar una copia de prueba y actualizar la lista desde Nuxt.

Para conectar una instancia existente de ManagerServer, establece `MANAGER_BACKEND_URL` con su origen. El valor predeterminado es `http://127.0.0.1:5000`. En modo Server, inicia sesión desde el enlace ofrecido por ManagerWeb y vuelve a la pestaña de Nuxt. Las dos interfaces comparten la cookie de sesión emitida por ManagerServer.

El comando `dev` inicia Nuxt en el puerto local 3101 y un proxy en el 3100. Este proxy reenvía todas las rutas originales y la API a ManagerServer, preservando los métodos, consultas, cookies y redirecciones. La aplicación Nuxt se sirve en `/app/`. Puedes sobrescribir los puertos mediante `MANAGER_WEB_PORT` y `MANAGER_NUXT_PORT`.

## Funciones disponibles

- Selección y navegación multiempresa usando los enlaces de `/api4`.
- Resumen de empresa con recuentos de clientes y facturas calculados en el servidor y moneda base configurada.
- Listados de clientes, proveedores y facturas con búsqueda global y paginación desde `/api2`.
- Creación, edición, consulta y eliminación confirmada de clientes y proveedores mediante `/api4`.
- Edición de campos personalizados de texto, número, fecha, casilla y selección múltiple cuando están configurados y disponibles para el usuario.
- Catálogos de impuestos, monedas, tipos de cambio, cuentas y grupos de balance y resultados, divisiones y cuentas de control. Edición de la moneda base.
- Vista de factura en español mediante endpoints tipados de `/api4`.
- Tema claro/oscuro, interfaz adaptable y acceso a la interfaz original.

Usa la versión de ManagerServer de este repositorio para disponer de las correcciones de autorización, filtrado, períodos bloqueados y tipos de objetos. Las acciones de escritura se derivan de los permisos del servidor. Los formularios utilizan `lossless-json` para preservar decimales y propiedades existentes, además de los valores predeterminados configurados y la protección de versiones al actualizar. Los totales de los documentos se muestran tal como los genera ManagerServer.

## Verificación y compilación

```bash
npm run typecheck
npm run generate
npm run api:validate
```

`api:validate` requiere que ManagerServer esté compilado en Debug. Arranca temporalmente dos procesos de ManagerServer con puertos libres y directorios de datos independientes, ejecuta las pruebas y elimina sus propios directorios al terminar. Las seis diferencias de la fase 0 son comprobaciones obligatorias y cualquier fallo interrumpe la validación.

Para actualizar los tipos TypeScript generados a partir de una instancia del backend con OpenAPI disponible:

```bash
MANAGER_BACKEND_URL=http://127.0.0.1:5100 npm run api:types
```

La publicación estática de Nuxt reside en `.output/public/`. Un servidor HTTP de producción debe servir esos recursos bajo `/app/`, con fallback de SPA para rutas profundas, y enviar el resto del origen a ManagerServer. El proxy incluido en `scripts/dev.mjs` está destinado al desarrollo local.

Consulta el [plan técnico](../docs/plan-frontend-nuxt.md), los [resultados de fase 0](../docs/fase-0-manager-web.md) y el [avance de formularios y correcciones](../docs/fase-1-manager-web.md).
