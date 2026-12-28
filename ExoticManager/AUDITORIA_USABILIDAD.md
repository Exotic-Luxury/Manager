# Auditoría de usabilidad de ExoticManager

22 de diciembre de 2026, America/Bogota.

## Alcance y método

Se revisaron los 60 módulos habilitables con una cuenta administrativa de ensayo. El recorrido incluyó los listados, pestañas, formularios de alta, numeración y enlaces internos. Chromium ejecutó las comprobaciones a 1366 y 320 px de ancho con axe-core para los criterios WCAG 2.0, 2.1 y 2.2 de niveles A y AA disponibles en esa herramienta. Las pruebas funcionales utilizaron empresas sintéticas independientes en staging, con el backend Django y PostgreSQL reales.

| Grupo | Módulos revisados | Flujos funcionales ejercitados |
| --- | ---: | --- |
| General | 6 | Resumen, historial, carpetas, soporte, adjuntos y presupuestos de proyectos |
| Ventas | 8 | Clientes, cotizaciones, órdenes, facturas, recargos, tiempo facturable, certificados de retención y notas de crédito |
| Compras | 5 | Proveedores, cotizaciones, órdenes, facturas y notas de débito |
| Inventario | 9 | Almacenes, recepciones, entregas, bajas, traslados, productos, kits, producción y servicios |
| Tesorería | 6 | Cuentas bancarias, cobros, pagos, transferencias, conciliación y reglas de extractos |
| Activos | 5 | Registro, adquisiciones, depreciación, amortización, inversión y valoración |
| Contabilidad | 6 | Plan de cuentas, asientos, saldos iniciales, capital, cuentas especiales e informes |
| Personal | 3 | Registro de empleados, nómina, reclamaciones de gastos y reembolsos |
| Configuración | 12 | Monedas, impuestos, divisiones, campos, preferencias, correo, recurrencias, portales, extensiones, plantillas, recuperación e integraciones |
| **Total** | **60** | |

## Hallazgos y correcciones

| Hallazgo | Corrección |
| --- | --- |
| Las tablas anchas impedían desplazar su contenido mediante el teclado | Se añadieron regiones desplazables identificadas y foco de teclado visible en los componentes de tablas. |
| Los formularios de pagos, recibos y saldos iniciales excedían el ancho de una pantalla de 320 px | Los encabezados, botones, columnas de campos y grupos de acciones se adaptan al espacio disponible. |
| El detalle de mensajes, eventos de integración y reglas bancarias podía quedar fuera de la vista | Los detalles se abren en un diálogo común con título accesible, desplazamiento interno, cierre mediante Escape y recuperación del foco. |
| Las reversiones, altas de credenciales, presupuestos y ajustes de valoración podían aparecer lejos de la acción que los abrió | Se trasladaron a diálogos de operación y los errores de las solicitudes se muestran dentro del formulario correspondiente. |
| La navegación podía conservar un desplazamiento de una página anterior | El cambio de módulo o pestaña sitúa el contenido al inicio y dirige el foco al área de trabajo. |
| Las pantallas de carpetas, recurrencias, extensiones y accesos del portal tenían paneles con espaciado irregular | Los encabezados, formularios, secciones y acciones usan márgenes y separación coherentes con Soporte interno. |
| Las tasas de cambio y otros importes de catálogo se mostraban con ceros decimales de almacenamiento | Se presentan como cifras decimales exactas, sin ceros finales innecesarios y alineadas por columna. |
| La creación de empresa permitía repetir la acción mientras estaba en curso y la copia del enlace privado carecía de confirmación | Se incorporaron estado de guardado, cancelación, validación de longitud y confirmación visible de copia. |
| Los errores de formularios largos podían aparecer fuera de la pantalla | Se desplaza el formulario hacia el aviso y se le da foco cuando está fuera de la vista. |

Los cambios se concentran en React, CSS y pruebas Playwright, con el amarillo `#E3C922` como color de las acciones principales.

## Resultado de la revisión

| Control | Primera pasada | Pasada final |
| --- | ---: | ---: |
| Módulos recorridos | 60 | 60 |
| Vistas y rutas revisadas | 191 | 199 |
| Rutas de creación abiertas | 57 | 61 |
| Vistas móviles con infracciones detectadas por axe-core | 68 | 0 |
| Formularios con desbordamiento de página a 320 px | 3 | 0 |
| Errores JavaScript o respuestas API fallidas durante el recorrido de lectura | 0 | 0 |

La pasada final amplió la detección de vistas disponibles tras la carga de los módulos diferidos. Se comprobó además la creación, modificación y contabilización de documentos en recorridos funcionales, junto con búsquedas exactas, descarga de archivos, copia de enlaces, permisos, paginación, guía de inicio, webhooks firmados y recuperación.

## Verificación funcional y transaccional

- Compilación de producción de TypeScript y Vite correcta.
- 157 pruebas del backend aprobadas.
- 40 escenarios de navegador aprobados, incluidas las cuatro variantes adicionales de valoración de inventario, después de ajustar los localizadores de las pruebas que requerían nombres de controles específicos.
- Copia de seguridad descargada, hash SHA-256 verificado y recuperación PostgreSQL en una base aislada completada. Las 13 comprobaciones de recuperación fueron satisfactorias.
- Los 14 verificadores de integridad de staging aprobaron sobre el estado final, incluida la verificación de adjuntos.
- Base local disponible con PostgreSQL y Redis saludables, una empresa y cero asientos inválidos.
- Staging con 94 empresas sintéticas y 927 asientos, débitos y créditos de 153.046,80 COP por lado, cero asientos inválidos. Los resultados del libro mayor de las 59 empresas del punto de partida se conservaron exactamente.
- Se deshabilitaron los 23 usuarios temporales de auditoría y se comprobó que las credenciales de servicio y suscripciones temporales estuvieran revocadas o deshabilitadas.

La auditoría cubre los módulos, las rutas y los escenarios enumerados con datos sintéticos. Las combinaciones de datos históricos reales y permisos específicos requieren la aceptación de negocio prevista en el plan de implementación.

## Evidencia y acceso

- [Resultado inicial de las vistas](var/usability-audit/before.json), [resultado de la primera corrección](var/usability-audit/after.json) y [resultado final](var/usability-audit/final.json).
- Capturas de los módulos [General y Comercial](var/usability-audit/final/contact-sheet-1.png), [Inventario, Tesorería y Activos](var/usability-audit/final/contact-sheet-2.png) y [Contabilidad, Personal y Configuración](var/usability-audit/final/contact-sheet-3.png).
- [Regresión de interfaz](frontend/e2e/usability.spec.ts), [pruebas del backend](var/usability-audit/backend.log) y [compilación final](var/usability-audit/build-final.log).
- [Recuperación PostgreSQL](var/usability-audit/e2e-recovery.log) y [libro mayor de staging](var/usability-audit/stage-verify_ledger.json).
- [Aplicación local](http://127.0.0.1:8010/) y [staging aislado](https://127.0.0.1:8443/).
