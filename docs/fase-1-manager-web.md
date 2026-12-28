# Fase 1 — Correcciones de API y formularios contables

## Correcciones verificadas

| Diferencia de fase 0 | Implementación |
| --- | --- |
| Filtro `Keys` | `GetObjectBatchEndpoint` aplica el filtro al conjunto de objetos y devuelve únicamente las claves solicitadas. |
| Filtro posterior a la paginación | Los filtros del recurso se ejecutan antes de `Skip` y `Take`. La respuesta incluye `totalRecords` del conjunto filtrado. |
| Bloqueo contable | Los endpoints de creación, edición y eliminación individuales y por lotes utilizan `AccountingPeriodValidation`. La UI original comparte la lógica de validación. Los lotes se comprueban antes de persistir cualquier elemento. |
| GUID de otro tipo | `ObjectMutation` verifica el tipo existente y las claves reservadas de Manager antes de modificar o eliminar. Un `PUT` de un GUID inexistente se rechaza. El borrado repetido de un registro ya ausente conserva su comportamiento idempotente. |
| Vista genérica y permisos | `GetViewV1` invoca el flujo autenticado y autorizado de la vista específica, incluido el despacho por entidad. |
| Alta de empresa | `PostBusiness` exige perfil administrador en modo Server y omite la acción de creación en la lista de empresas de usuarios restringidos. |

Los enlaces de objetos `GET /api4/...` también conservan la clave en la navegación por `q`. Las colecciones publican acciones de creación, edición y eliminación de acuerdo con los permisos del usuario. Para nuevos formularios, los valores predeterminados configurados por empresa se descubren a través de `_links.defaults`.

La API individual de actualización admite opcionalmente `expectedTimestamp`, que ManagerWeb proporciona con precisión completa para detectar modificaciones concurrentes. Los clientes existentes que no utilizan este parámetro mantienen la actualización convencional.

## Formularios y catálogos implementados

- Clientes y proveedores con contacto, direcciones, estado, límite de crédito, moneda, división, cuenta de control y preferencias aplicables. Listas con búsqueda paginada y acciones permitidas.
- Campos personalizados configurados de texto (incluido desplegable), número, fecha, casilla y selección múltiple para clientes, proveedores e impuestos. Los campos bloqueados para edición manual se presentan deshabilitados. Los valores de campos clásicos e imágenes se conservan para su gestión desde Manager original.
- Impuestos con tasa cero, importe completo, tasas simples y múltiples, cuenta contable, inversión del sujeto pasivo y títulos de documento.
- Moneda base, monedas extranjeras y tipos de cambio por fecha.
- Cuentas y grupos del balance y del resultado, con selectores, posición, clasificación de flujo de efectivo e impuesto predeterminado donde corresponde.
- Divisiones y cuentas de control de clientes y proveedores.
- Formularios Nuxt UI adaptables con validaciones, selección de relaciones del backend, confirmación explícita de eliminación, aviso de cambios pendientes y mensajes de respuesta del servidor.

Los formularios conservan las propiedades del DTO original, incluidas las claves de relaciones, propiedades históricas y campos personalizados que la pantalla no modifica. Para valores monetarios y versiones se utiliza JSON sin pérdida de precisión. La creación y la edición utilizan los endpoints de ManagerServer y su historial de cambios.

## Verificación

Las pruebas automatizadas de API se ejecutan en instancias aisladas Desktop y Server. Se obtuvieron **67 comprobaciones correctas**, incluidas las seis regresiones, las acciones de solo lectura, el enlace por GUID, los datos predeterminados, el rechazo de una versión desactualizada y la atomicidad de un lote con una factura en período cerrado.

La compilación de .NET sigue informando de vulnerabilidades en dependencias preexistentes, ya identificadas en la fase 0. El proceso termina correctamente.

Las pruebas de navegador utilizaron empresas temporales de ManagerServer, con creación y edición de clientes y proveedores, importes decimales, impuestos simples y múltiples, monedas, tipos de cambio, cuentas y grupos contables, divisiones y cuentas de control. Se comprobó la selección de relaciones por GUID y el flujo de eliminación con confirmación. También se guardaron y leyeron los cinco tipos de campos personalizados, preservando los valores clásicos y los valores bloqueados del registro original.

`npm run typecheck` y `npm run generate` terminaron correctamente. La salida estática se verificó bajo `/app/` con recarga de rutas profundas, formulario en 390 px y autenticación de un usuario restringido de ManagerServer. El lector pudo consultar su cliente, con campos deshabilitados y sin acciones de creación, edición ni eliminación. No se detectaron errores JavaScript en esas verificaciones finales.
