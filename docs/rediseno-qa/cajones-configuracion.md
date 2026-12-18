# QA Área F2 · Cajones de administración y configuración

Cajones: Tareas programadas (PRG), Taller (TAL), Sistema/Backend (BAK) y Configuración (CFG).
Inventario de origen: `docs/rediseno-inventario.md` (secciones PRG, TAL, BAK, CFG).
Entorno: backend local (copia de datos reales, `127.0.0.1:8800`) + Vite `localhost:5180`, Playwright en contexto aislado con `/api/settings` interceptado (los PATCH de ajustes no llegaron nunca al backend).

Leyenda: `[x]` el elemento se conserva y se ha comprobado (visual y/o en funcionamiento). `[ ]` no pasa o no se ha podido comprobar; va con una frase.

## Qué se comprobó

- Capturas 1440×900 y 390×844 en Visión (alba, medianoche, aurora, salvia), Juguete (crema, tinta, caramelo, mono) y Teatro (oscuro y claro). Están en `design-review/fase2/drawers/` (sin versionar).
- Funcional, Configuración: flechas en la tablist, deslizador, barra «Cambios sin guardar», Guardar (PATCH completo, solo interceptado), perfil rápido + Descartar, cambio de diseño al instante, Esc cierra. Sin errores de consola.
- Funcional, Tareas programadas contra el backend real: historial (15 filas), crear «ZZ prueba F2 (borrar)», pausar/activar, abrir/cancelar edición, borrar. Verificado que no queda ninguna tarea de prueba.
- Contraste AA automático (texto visible, 8 temas × 3 cajones): sin fallos salvo los de abajo.
- `npx tsc -b`: sin errores en mis archivos (hay errores ajenos en `notes/editorCommands.ts`, `agents/AgentDetail.tsx` y `system/JobsSection.tsx`, no tocados).

## Tareas programadas (PRG-01 a PRG-xx)

- [x] PRG-01..PRG-12 Cabecera (título, contador, Nueva, Actualizar, Cerrar), carga, auth Bearer, estados vacío/error/nota, orden, sondeo: lógica intacta; cabecera y Nueva/Actualizar/Cerrar comprobados; crear/borrar real OK.
- [x] PRG-13..PRG-20 Tarjeta: avatar, nombre, «Automática», «Ejecutando…», regla, próxima, última ejecución, cinco estados: comprobados con datos reales. En Juguete la tarjeta se tiñe con el color del agente.
- [x] PRG-21 Interruptor Activar/Pausar: PATCH 200, tarjeta atenuada (`data-enabled=false`).
- [ ] PRG-22 «Ejecutar ahora»: se conserva el código, pero NO se pulsó para no lanzar trabajos reales.
- [x] PRG-23 Editar: formulario precargado abierto y cancelado.
- [x] PRG-24 Borrar con doble confirmación (DELETE 200; las «Automática» sin papelera).
- [x] PRG-25..PRG-26 Historial y filas expandibles (15 filas).
- Formulario (resto de PRG: frecuencias, días, presets, vista previa cron, entrega a Telegram): [x] comprobado en Visión/aurora y en la creación real; todos los controles ≥44 px en móvil.
- Añadido: franja resumen (Activas / Próxima / Con error) en Visión y Juguete; oculta en Teatro.

## Taller (TAL-01 a TAL-37)

- [x] TAL-01..TAL-08, TAL-15..TAL-24, TAL-29..TAL-32, TAL-34, TAL-37: cabecera, volver (móvil), lista + detalle, estados (17), insignias de tests/CI, resumen, archivos, verificación, actividad: comprobados con datos reales en Visión, Juguete y Teatro, 1440 y 390.
- [x] TAL-09..TAL-14 Formulario «Nueva tarea» (título, instrucciones, rama base, nota de seguridad): comprobado abierto en Visión/aurora; sin enviar.
- [ ] TAL-13 «Lanzar», TAL-25 «Cancelar», TAL-26/27 «Fusionar», TAL-28 «Descartar», TAL-33 «Pedir cambios», TAL-31 «Ver cambios»: lógica intacta, estilos aplicados, pero NO se ejecutaron (serían acciones reales sobre trabajos de Valencia).
- [ ] TAL-35..TAL-36 Estado ocupado / limpieza al cambiar de tarea: sin cambios de código; no ejercitados.

## Sistema / Backend (BAK-01 a BAK-46)

- [x] BAK-01..BAK-15 Cabecera, carga, tiles (coste, llamadas, tokens, conexiones), tabla de uso con orden, total, «Ver todo», vacío, conexiones: comprobados en Visión, Juguete y 390 (la tabla ya cabe en móvil).
- [x] BAK-16..BAK-17, BAK-22..BAK-24 Memoria: cabecera, pestañas, listas y «Olvidados» visibles y estilados.
- [ ] BAK-18..BAK-21, BAK-25 «Aprender del chat», Añadir/Guardar preferencia o dato, limpiar contexto: lógica intacta; no se pulsaron para no escribir en la memoria.
- [x] BAK-26..BAK-31, BAK-35 Autonomía: interruptores, selector de calendario, ciudad, minutos, actividad reciente visibles.
- [ ] BAK-32..BAK-33 «Sincronizar Garmin ahora», «Revisar tiempo y correo»: no pulsados (acciones reales).
- [x] BAK-34 Texto de apoyo hacia Tareas programadas.
- [x] BAK-36..BAK-41 Desarrollador: lista de turnos, cabecera, cascada de pasos, leyenda, vacío (cascada vista en Visión/salvia).
- [x] BAK-42..BAK-45 Registro de herramientas, memoria del proceso, entorno, zona horaria.
- [x] BAK-46 Cuotas y modelos viven en Configuración (CFG-26..42). Corregido el subtítulo heredado de «Preferencias del sistema» (`BackendDrawer.tsx`): ahora «Se cambian solo aquí; los avisos y la apariencia están en Configuración.»

## Configuración (CFG-01 a CFG-51)

- [ ] CFG-02 Cabecera y pestañas: CAMBIA a propósito. Antes 3 pestañas (General/Modelos/Motor); ahora 6: Apariencia, Asistente, Avisos, Viajero, Modelos de IA, Motor de código. Subtítulo nuevo: «Apariencia, asistente, avisos, modelos de IA y motor de código». Navegación con flechas/Inicio/Fin; en escritorio es una columna lateral y en móvil una fila desplazable.
- [x] CFG-01, CFG-03..CFG-07 Entrada, barra de guardado, Guardar, Descartar, sincronización, foco al abrir: comprobados (ver funcional arriba).
- [ ] CFG-08..CFG-09 Temas «Oscuro»/«Claro»: ya no son dos tarjetas; ahora es `AppearancePicker` (diseño + tema), arriba y destacado. Equivalente y superior, pero distinto.
- [x] CFG-10 El tema/diseño persiste (PATCH al cambiar).
- [x] CFG-11..CFG-12 Agentes vivos y aviso de movimiento reducido (pestaña Apariencia).
- [x] CFG-13..CFG-17 Tono, voz, tres deslizadores (pestaña Asistente).
- [x] CFG-18..CFG-21 Perfil de viajero (pestaña Viajero), aviso de privacidad, guardado con el pie común.
- [x] CFG-22..CFG-25 Push (pestaña Avisos). El título de la sección es solo para lectores de pantalla para no duplicar «Notificaciones». Estados reales dependen del navegador; no se activó push.
- [x] CFG-26..CFG-35 Puente agy, cupos, claves, cuota AI Studio, aviso de cupo (pestaña Modelos de IA).
- [x] CFG-36..CFG-42 Explicación, perfiles rápidos (probado uno + Descartar), aviso de puente apagado, modelo y razonamiento por agente.
- [x] CFG-43..CFG-48 Motor de código: explicación, selector, ID manual, razonamiento, aviso de puente, Vertex.
- [ ] CFG-49 Preferencias duplicadas en Sistema: sin cambios.
- [x] CFG-50..CFG-51 Sin cambios.
- Añadido (Encargo 2): tarjeta de solo lectura «Atención» en Avisos con `GET /api/attention` (pushes de hoy, en cola, estadísticas por tema).
- [x] **Horario de avisos** (solo lectura) con `settings.attention` de `GET /api/settings`: «Silencio de 23:00 a 07:30 · Resumen a las 09:00 y 18:00 · Máx. 10 avisos al día» (píldoras con icono; «Sin horas de silencio» si `quiet_hours` es `off`; «aviso/avisos»), más la nota «Solo lectura… se cambia en la configuración del servidor (`.env`: `QUIET_HOURS`, `DIGEST_TIMES`, `MAX_PUSH_PER_DAY`)». Componente `settings/AttentionSchedule.tsx`. Comprobado en Visión alba/medianoche, Juguete crema/tinta y Teatro (1440 y 390). Teatro: las dos cifras («Avisos enviados hoy» / «En cola») se veían pegadas; ahora son cajitas.

## Contraste: pendientes honestos

- [x] Falso positivo: «Guardar» (≈2,2–4,4:1) es el botón deshabilitado cuando no hay cambios; los deshabilitados están exentos de AA.
- [ ] «Puente host inactivo (<urlopen e…» 11 px: 4,49:1 en Visión/aurora y 4,20:1 en Juguete/caramelo (límite 4,5). Es el color de aviso heredado de `OptionCard`; no lo cambié por ser tokens compartidos.
- [x] «de N» de la franja de Tareas en Juguete crema/caramelo (3,4:1): corregido subiendo la opacidad (0,85); no re-medido tras el cambio.

## Decisiones de diseño

- Patrón por cajón: `XPanel` (contenido interno reutilizable, sin marco: props `open`, `onClose?`, `showHeader`) + `XDrawer` (`DrawerShell` + Panel). Los nombres exportados originales se mantienen. Preparado para ventanas flotantes.
- Estilos solo por hooks semánticos (`drw-*`, `cfg-*`, `data-tone`, `data-status`…) en `web/src/styles/area.drawers.css`; Teatro conserva sus clases Tailwind. Sin colores fijos: todo con tokens.
- Visión: baldosas planas `--surface-subtle`, presets en píldora, secciones con aire. Juguete: baldosas opacas con sombra, iconos de color por sección, tarjetas teñidas por agente, días/presets grandes.
- Configuración: un único `<form>` con un solo estado «sin guardar» para todas las pestañas; en escritorio navegación lateral (ancho 58 rem) y en móvil fila desplazable.
- Sistema se mantiene como un solo scroll con secciones plegables (sin pestañas) para no alterar el comportamiento de Teatro.
- Al cerrar un cajón se pierde su estado local sin guardar (el Panel vive dentro de `DrawerShell`, que se desmonta); antes era igual en Tareas, ahora también en Taller, Sistema y Configuración (el borrador de Configuración ya se descartaba al cerrar).
- Langfuse no está en estos cajones (solo en el detalle de agente).
- `kit.tsx` (retrocompatible): `IconTile` expone `data-tint`; `DrawerHeader` añade la clase `ui-drawer-header` y `onClose` pasa a ser opcional (sin X si no se da).
- `z-index` 60 para `.drawer-panel` con `[data-drawer]` en escritorio: la píldora superior de Juguete (z-50) tapaba la cabecera del cajón.
