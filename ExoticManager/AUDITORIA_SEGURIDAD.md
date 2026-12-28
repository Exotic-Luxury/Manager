# Auditoría de seguridad de ExoticManager

**Fecha:** 22 de diciembre de 2026 (America/Bogota)  
**Ámbito:** Django/DRF, PostgreSQL, Redis, Django Channels, React, administrador, portales de clientes y webhooks salientes.  
**Entornos verificados:** base PostgreSQL de pruebas, instancia local y staging de calificación con dos réplicas HTTPS y empresas sintéticas.

## 1. Resumen ejecutivo

La auditoría comprobó la autorización por empresa, módulo, rol y objeto, las credenciales de servicio, las sesiones del portal de clientes y el ciclo de entrega de webhooks. Se ejecutaron 11 pruebas de reproducción sobre el código anterior. Las 11 fallaron y pasaron después de las primeras correcciones. Se ampliaron esas pruebas para cubrir otros límites de autorización y escenarios de abuso.

Los hallazgos de mayor impacto permitían consultar datos indirectamente a través del historial y las integraciones, reasignar un portal con accesos vigentes, ejecutar entregas de webhook después de retirar la autorización y utilizar credenciales revocadas mientras una escritura esperaba un bloqueo.

La auditoría de dependencias identificó una vulnerabilidad moderada en Pillow, sin versión corregida publicada al momento de la revisión. Se restringió y verificó la decodificación de imágenes tanto al recibirlas como al generar PDFs. El riesgo de la dependencia permanece identificado hasta que exista una actualización estable.

## 2. Hallazgos y correcciones

| ID | Severidad | Hallazgo | Corrección aplicada |
|---|---|---|---|
| S01 | Alta | El historial podía revelar descripciones de solicitudes privadas de soporte y vínculos con registros de módulos restringidos. | La consulta de auditoría comprueba la visibilidad del objeto y los módulos referenciados en las imágenes anterior y posterior del registro. Se protege también la información de credenciales e integraciones. |
| S02 | Alta | Un administrador de empresa con permisos parciales en Integraciones podía leer eventos de módulos restringidos y gestionar suscripciones o credenciales de otros ámbitos. | Los eventos, suscripciones, entregas y credenciales quedan limitados por los módulos autorizados. La emisión y rotación vuelven a validar el alcance y las facultades de escritura. |
| S03 | Alta | Un portal existente podía cambiar de cliente conservando sus enlaces de acceso. También era posible emitir enlaces para clientes sin permiso de consulta. | El cliente es inmutable una vez creado el portal. La administración del portal exige acceso al cliente y la emisión del enlace exige permisos sobre los documentos habilitados. Las sesiones externas comprueban continuamente la vigencia del emisor, la empresa, los módulos, el cliente y el enlace. |
| S04 | Alta | El worker podía entregar webhooks en cola después de deshabilitar la empresa, el módulo de Integraciones, el módulo del evento o el tipo de evento de la suscripción. | Se revalida la autorización al reclamar la entrega y después de resolver DNS. Una revocación detiene el envío, y una pausa o cambio concurrente de configuración devuelve la entrega a la cola cuando corresponde. |
| S05 | Alta | Una credencial de servicio ya autenticada conservaba su autorización si se revocaba o rotaba antes de adquirir el bloqueo de empresa. | La transacción vuelve a leer el usuario, sus permisos y la credencial activa, su hash y expiración bajo el bloqueo de empresa. |
| S06 | Alta | Una sesión WebSocket de un usuario restringido recibía identificadores de solicitudes privadas de soporte. La validación de origen se limitaba al hostname. | Se aplican orígenes exactos con esquema y puerto, la sesión y los permisos se verifican durante la conexión, y las notificaciones de soporte se filtran por titular. Los módulos con restricciones adicionales reciben invalidaciones de consulta sin identificadores privados. |
| S07 | Media | Las comprobaciones de permisos dependían de que el método del endpoint llegara a ejecutarlas. Algunos métodos no autorizados podían alcanzar la negociación de contenido o los metadatos REST. | Se introdujo una comprobación de empresa y recurso en los permisos de DRF, previa al procesamiento del cuerpo y a OPTIONS. Los metadatos usan claves en snake_case. |
| S08 | Media | El acceso a la documentación OpenAPI era público y varias respuestas privadas no declaraban una política de caché restrictiva. | El esquema exige sesión de administrador de plataforma, y los endpoints API y del portal declaran no-store. El frontend compilado incluye una política CSP para scripts, objetos, formularios, conexiones y marcos. |
| S09 | Media | El inicio de sesión REST y del administrador carecía de un límite de intentos compartido por los procesos. | Se añadieron contadores atómicos Redis por cuenta y origen, además de un límite global de cuenta. Se usa el mismo control en el administrador, la API y el portal. Las credenciales REST de servicio tienen límites independientes de lectura y escritura. |
| S10 | Media | Las comprobaciones de destinos de webhook requerían reforzar los casos de transición IPv6, puerto y discrepancia entre analizadores de URL. | Se exige HTTPS salvo destinos locales expresamente autorizados, se comprueban todos los resultados DNS y se rechazan redes no autorizadas y direcciones de transición. La conexión conserva la IP validada, el Host original y el SNI, sin redirecciones. |
| S11 | Media | El parser admitía lecturas JSON sin límite propio y números que desbordaban a valores no finitos. Los campos de imagen históricos podían llegar al generador PDF sin validación equivalente a los campos nuevos. | Se impuso un máximo de 5 MiB, se rechazan números no finitos, se restringen los decodificadores a PNG/JPEG/GIF/WebP y se verifican tamaño, píxeles y decodificación antes de renderizar. |
| S12 | Media | El sitio de Django Admin permitía ingresar a cualquier usuario staff activo, con la autorización dependiente de cada administrador de modelo. | El acceso al sitio completo y al formulario de autenticación se restringe a superusuarios activos con permiso staff. |

Se respetó la convención de respuestas JSON en snake_case. La autorización de documentos continúa utilizando el servicio y los módulos del recurso correspondiente. Los controles del historial y las notificaciones respetan la visibilidad de los objetos secundarios.

## 3. Aislamiento y protección de la API

| Identidad | Empresa autorizada | Empresa ajena |
|---|---|---|
| Sin autenticar | 401/403 en endpoints protegidos | 401/403 |
| Propietario | Operaciones de módulos habilitados y autorizados | 404 |
| Editor | Lectura y escritura de módulos concedidos | 404 |
| Consulta | Lectura de módulos concedidos, mutaciones denegadas con 403 | 404 |
| Credencial de servicio | Alcance explícito de lectura/escritura, expiración y revocación | 404 |
| Superusuario de plataforma | Gestión transversal habilitada por diseño | Acceso administrativo explícito |

La matriz automatizada recorrió **94 colecciones REST** con GET, OPTIONS y POST bajo tres identidades y contextos no autorizados, para un total de 846 solicitudes. También se probaron 13 endpoints directos, incluidos informes, PDF, campos personalizados e Integraciones. La regresión verifica IDs de otra empresa, acceso de solo lectura, credenciales de alcance limitado, CSRF y rechazo de enlaces de portal revocados.

Las restricciones relacionales de PostgreSQL usan claves de empresa compuestas y triggers de integridad para evitar referencias cruzadas y preservar los movimientos contables. El aislamiento de lectura lo aplica la capa de autorización de Django/DRF. La base compartida no implementa Row-Level Security de PostgreSQL. El usuario técnico de base de datos requiere protección como credencial de infraestructura.

### Límites de acceso

Valores iniciales configurables por entorno en los settings de Django.

| Control | Límite | Configuración |
|---|---:|---|
| Inicio de sesión por cuenta y origen | 10 intentos / 5 minutos | `AUTH_LOGIN_ACCOUNT_LIMIT` |
| Inicio de sesión por cuenta (todos los orígenes) | 30 intentos / 5 minutos | `AUTH_LOGIN_GLOBAL_ACCOUNT_LIMIT` |
| Inicio de sesión por IP de origen | 120 intentos / 5 minutos | `AUTH_LOGIN_IP_LIMIT` |
| Credencial de servicio, consultas | 600 solicitudes / minuto | `SERVICE_API_READ_LIMIT` |
| Credencial de servicio, mutaciones | 120 solicitudes / minuto | `SERVICE_API_WRITE_LIMIT` |
| Cuerpo JSON | 5 MiB | `DATA_UPLOAD_MAX_MEMORY_SIZE` (Django) |

Los intervalos se ajustan con `AUTH_LOGIN_WINDOW_SECONDS` y `SERVICE_API_WINDOW_SECONDS`. Los orígenes exactos de WebSocket se ajustan con `DJANGO_WEBSOCKET_ALLOWED_ORIGINS`. Los límites se comparten entre réplicas mediante Redis. El exceso devuelve HTTP 429 y Retry-After en la API. Si Redis deja de estar disponible, la admisión de nuevas autenticaciones y las solicitudes autenticadas mediante credencial de servicio se cierran con error temporal. El proxy de producción debe sobrescribir X-Forwarded-For, como ocurre en el staging verificado.

## 4. Webhooks y tiempo real

- Los secretos se cifran con Fernet y las entregas salientes se firman con HMAC-SHA256 sobre el timestamp y los bytes exactos del cuerpo.
- La lista autorizada de destinos se evalúa al registrar y al ejecutar una suscripción. La resolución DNS de todas las direcciones se verifica, se bloquean redes reservadas, link-local, multicast, metadata y destinos privados no autorizados.
- Se verifica TLS, se preserva el nombre TLS del receptor y se deshabilitan los redireccionamientos y el uso implícito de proxies. Las excepciones privadas requieren configuración explícita.
- Se comprobó el aislamiento de las entregas por empresa, la revocación antes de la conexión de red, el reintento tras HTTP 503 y una entrega posterior con HTTP 200.
- El receptor debe verificar firma y antigüedad del timestamp, además de deduplicar event_id en su propia transacción, tal como se documenta en el README. La prueba utilizó un receptor HTTPS controlado. Una solicitud HTTP que ya salió al receptor al momento de una revocación no puede retirarse.

## 5. Dependencias y análisis estático

| Análisis | Resultado |
|---|---|
| npm audit, dependencias de producción | 0 vulnerabilidades reportadas |
| npm audit, todas las dependencias | 0 vulnerabilidades reportadas |
| pip-audit, 65 paquetes instalados | 1 vulnerabilidad moderada en Pillow 13.0.0 |
| Bandit, aplicaciones y configuración | 0 alertas altas, 36 medias, 22 bajas |
| Ruff | Sin observaciones |
| mypy | Sin errores en 471 archivos |
| Esquema OpenAPI | Validado correctamente |
| Migraciones Django | Sin cambios pendientes |

Las 36 alertas medias de Bandit corresponden a interpolación de SQL de comandos de verificación, lectores SQLite y migraciones existentes. Se revisaron sus identificadores, constantes y parámetros. Los valores variables de las consultas se enlazan mediante parámetros y los nombres interpolados proceden de código o tablas predefinidas. No se identificó un punto de inyección SQL explotable desde los endpoints examinados. Las alertas bajas incluyen aserciones del ETL, subprocesos de respaldo con argumentos explícitos, escape XML y aleatoriedad utilizada para espaciar reintentos.

### Riesgo pendiente de dependencia

**CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9**, Pillow 13.0.0, severidad moderada. El aviso describe una operación vulnerable de división o módulo entero mediante ImageMath con imágenes en modo I. No existe una versión corregida publicada en PyPI en la fecha del informe. La aplicación y el código Python revisado de ReportLab no invocan ImageMath. Se reforzaron los límites y los formatos permitidos para imágenes nuevas e históricas. Corresponde actualizar la dependencia cuando se publique la versión corregida y repetir pip-audit.

Referencia: [Aviso de GitHub](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) · [Versiones de Pillow en PyPI](https://pypi.org/project/pillow/).

## 6. Verificación y evidencia

- Las 11 regresiones iniciales reprodujeron los fallos antes de los cambios y aprobaron con la primera corrección.
- Las pruebas HTTPS en ambas réplicas validaron 16 solicitudes de aislamiento, soporte privado y auditoría, CSRF, esquema y métricas restringidas, y las cabeceras CSP, HSTS, nosniff y anti-framing.
- Diez inicios de sesión incorrectos en una réplica devolvieron HTTP 403. El siguiente intento por la segunda réplica devolvió HTTP 429, aun enviando una cabecera de origen IP manipulada.
- Las pruebas de navegador verifican integración con webhook HTTPS firmado, reintentos, revocación de credenciales y reconexión WebSocket, además del recorrido de gestión de portal, emisión de acceso privado y revocación.

**Regresión final:** 184/184 pruebas aprobadas sobre PostgreSQL, incluidas las 27 pruebas específicas de seguridad. Duración de 5 min 34 s. La compilación Vite del frontend, las comprobaciones de Django, Ruff, mypy y la validación del esquema OpenAPI aprobaron.

**Conciliación contable de staging:** se validaron 96 empresas con 933 contabilizaciones y cero registros contables inválidos. Las 94 empresas y 927 contabilizaciones previas a la auditoría coinciden exactamente con su verificación anterior, incluidos sus importes de débito y crédito. Las seis contabilizaciones adicionales pertenecen exclusivamente a las dos empresas sintéticas de la auditoría.

Las dos pruebas Playwright se aprobaron sobre el incremento final. El health check local en el puerto 8010 y los tres accesos HTTPS de staging (8443, 8444 y 8445) devolvieron HTTP 200. El despliegue de staging aprobó la comprobación de Django con `check --deploy --fail-level WARNING`. Se deshabilitaron los tres usuarios y las dos empresas sintéticas al concluir, y se comprobaron sus credenciales, suscripciones y concesiones del portal revocadas. Se conservaron los registros contables de calificación y se eliminó el archivo temporal de contraseñas.

| Evidencia | Ruta |
|---|---|
| Pruebas automáticas nuevas | `tests/test_security.py` |
| Reproducción de fallos iniciales | `var/security-audit/regression-before.log` |
| Primera corrección | `var/security-audit/regression-first-fix.log` |
| Regresión completa | `var/security-audit/backend-verified.log` |
| Pruebas HTTP de staging | `var/security-audit/stage-http-verified.json` |
| Navegador en staging | `var/security-audit/stage-browser-verified.log` |
| Limpieza de cuentas sintéticas | `var/security-audit/stage-cleanup.json` |
| Conciliación contable | `var/security-audit/ledger-summary.json` |
| Dependencias Python | `var/security-audit/python-audit.json` |
| Análisis de código | `var/security-audit/bandit-verified.json` |
| npm, todas las dependencias | `var/security-npm-audit-full.json` |

Los registros de trabajo iniciales conservan los fallos reproducidos y las iteraciones de corrección. Las evidencias de calificación se guardan localmente en var/ y no incluyen credenciales en este informe.

## 7. Alcance residual

La auditoría se ejecutó con empresas sintéticas, en el proyecto local y en el staging de calificación. El entorno real de producción, su base de datos, los permisos de infraestructura y los sistemas externos receptores requieren una evaluación independiente. El inventario de vulnerabilidades de dependencias cubre paquetes Python instalados y paquetes npm, con las fuentes de avisos disponibles en la fecha de revisión.

La arquitectura utiliza una cuenta técnica de PostgreSQL para la aplicación y conserva el acceso transversal para superusuarios. La seguridad del host, la red interna, los secretos de producción y el administrador de plataforma siguen siendo fronteras de confianza de ese diseño.

## 8. Referencias técnicas

- [OWASP API Security Top 10 2023, autorización a nivel de objeto](https://api-security.owasp.org/editions/2023/en/0xa1-broken-object-level-authorization/)
- [OWASP API Security Top 10 2023, autorización a nivel de función](https://api-security.owasp.org/editions/2023/en/0xa5-broken-function-level-authorization/)
- [OWASP, prevención de SSRF](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
- [Django 6.1, seguridad](https://docs.djangoproject.com/en/6.1/topics/security/)
- [Django, lista de comprobación del despliegue](https://docs.djangoproject.com/en/6.0/howto/deployment/checklist/)
