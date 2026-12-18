# QA · Área F1 — Notas + Artefactos y Markdown

Estado: probado contra el backend local con el vault real de demo (39 notas: 29 agénticas, 5 personales, 5 pedidas;
carpetas `_ian`, 01_Proyectos, 02_Areas, Recetas, Ideas, Recordatorios) en 1440×900 y 390×844.
Notas: Visión Alba, Medianoche, Aurora; Juguete Crema, Tinta, Mono; Teatro oscuro. Artefactos (fixtures inyectadas en
`/api/chat/history`, más dos capturas reales de Elias): Visión Alba, Medianoche, Aurora; Juguete Crema, Tinta, Caramelo, Mono; Teatro claro.
Capturas en `design-review/fase2/notas-artefactos/` (no versionado). `npx tsc -b` verde. Consola sin errores propios
(solo `fonts.googleapis.com ERR_TUNNEL_CONNECTION_FAILED` de `index.html`, ajeno al área).

Escrituras: solo se creó y borró **una nota de prueba** (`00_Inbox/zz-prueba-f1.md`), borrada por la API y retirada de `.trash`.
El vault queda sin ficheros extra; el historial git de la copia conserva 4 commits «usuario: …zz-prueba-f1».

Leyenda: `[x]` conservado y comprobado · `[ ]` implementado/sin cambios pero **no comprobado en vivo** o con matiz (una frase).

## Notas (NOT)

### Página y lista
- [x] NOT-01 … NOT-03 Entrada de menú, ruta profunda, `#/notas` sin nota (mapa en escritorio, lista en móvil)
- [x] NOT-04 Tres columnas: en Visión columnas de cristal; en Juguete teselas opacas; Teatro sin cambios
- [x] NOT-05 … NOT-07 Navegación móvil lista/nota, conmutador Lista/Mapa, botón X del mapa
- [ ] NOT-08 Pantalla de error al abrir nota: sin cambios de lógica, no se provocó el 404
- [x] NOT-09 … NOT-11 Título, botón ⌘K y «Nueva nota» (creada y borrada la nota de prueba)
- [x] NOT-12 … NOT-15 Búsqueda, `#etiqueta`, resultados y crear desde la búsqueda (comprobado el buscador y el filtro; crear verificado vía «Nueva nota»)
- [x] NOT-16 Filtro de origen: ahora chips Personales / Pedidas / Agénticas / Todas con contador (ver decisiones)
- [x] NOT-17 El filtro sigue gobernando mapa y grafo local
- [ ] NOT-18 Estados de carga/error de la lista: sin cambios, no se forzó el fallo
- [x] NOT-19 … NOT-22 Recientes, carpetas, apertura automática y fila de nota (icono-tesela + insignia de origen)
- [x] NOT-23 Nube de etiquetas

### Cabecera y lectura
- [x] NOT-24 Cabecera: migas + insignia de origen (Tuya / Pedida / De Ian); el chip «Agéntica» queda solo en Teatro
- [x] NOT-25 Indicador de guardado, ahora «Guardado · hace Xs» (se actualiza cada 10 s)
- [ ] NOT-26 Error de guardado con reintento: sin cambios, no se forzó un fallo del servidor
- [ ] NOT-27 Enlace «Obsidian»: visible en las capturas; no se abrió el esquema `obsidian://`
- [x] NOT-28 Menú «Más acciones»
- [x] NOT-29 Borrar nota (probado por API con la nota de prueba)
- [x] NOT-30 Mostrar/ocultar panel de conexiones (escritorio)
- [ ] NOT-31 Hoja inferior «Conexiones» en móvil/tablet: botón «Conexiones» visible en móvil; no se abrió la hoja
- [x] NOT-32 Aviso de nota regenerada: todas las notas de `_ian/` muestran el aviso «Zona automática de Ian» (con el texto específico por ruta si existe); siguen siendo editables

### Editor
- [x] NOT-33 … NOT-37 CodeMirror, documento por nota, reemplazo externo, atajos, accesibilidad
- [x] NOT-38 Autocompletado `[[` (comprobado con `[[Rec`; lista estilada con tokens)
- [ ] NOT-39 Autocompletado `#`: el botón «#» lo dispara; la inserción de etiqueta se corrigió pero no se volvió a probar en vivo
- [x] NOT-40 Modo solo lectura: ahora usado por el conmutador Editar / Leer
- [x] NOT-41 … NOT-53 Vista previa (encabezados, énfasis, código, citas/callouts, tareas, viñetas, wikilinks, etiquetas, enlaces, propiedades): sin cambios de lógica; propiedades y callouts verificados en capturas
- [ ] NOT-48 / NOT-49 Ctrl+clic y abrir/crear al seguir un wikilink: sin cambios, no se pulsó en vivo
- [x] NOT-54 Autoguardado a 900 ms (probado: «Guardando…» → «Guardado · hace 10 s»)
- [ ] NOT-55 / NOT-56 / NOT-57 ⌘S, guardado al salir y al cambiar de nota: sin cambios, no se midieron
- [ ] NOT-58 … NOT-60 Conflictos y banner: sin cambios, no se pudo simular un cambio externo sin tocar el vault

### Conmutador, panel y grafo
- [x] NOT-61 … NOT-66 Atajo ⌘K, modal, recientes (personales primero), búsqueda, fila y crear (Visión, Juguete, Teatro)
- [ ] NOT-67 Conmutador sin notas: no probado (el vault no está vacío)
- [x] NOT-68 … NOT-72 Pestañas, conexiones, enlaza a, enlazan aquí, «Ian la cita en»
- [ ] NOT-73 / NOT-74 / NOT-76 Sugerencias de enlace y recarga tras revisar: solo estilo (clases `notes-suggest`); no se aceptó ningún enlace para no tocar notas reales
- [x] NOT-75 / NOT-77 Nota suelta e historial (con «Tú» / «Ian»)
- [ ] NOT-78 / NOT-79 Grafo local con profundidad e Índice: pestañas visibles; no se probó la profundidad
- [x] NOT-80 … NOT-90 Mapa global: colores de carpeta desde tokens (`--chart-N`, sin `--chart-3` que es el violeta de Ian), anillo de papel, aristas de Ian discontinuas, hover, clic, arrastre, etiquetas, conmutador «Sugeridas por Ian», cabecera flotante, resalte, encaje
- [ ] NOT-90 En móvil el grafo queda pequeño en el centro del lienzo (encaje original sin cambios)
- [x] NOT-91 / NOT-92 Reduced-motion y repintado al cambiar `data-theme` (los colores se recalculan por dibujo)
- [x] NOT-93 / NOT-94 Apertura desde otras vistas y wikilinks en el chat (sin cambios de lógica)

## Artefactos y Markdown (ART)

- [x] ART-01 … ART-05 Tipos, renderizado, boundary, autor y ubicaciones (`artifactAgentKey` → color de agente)
- [x] ART-06 / ART-07 Cabecera «Autor · título» y etiquetas por tipo («Elias · Captura del navegador»): punto + título + rol; en Juguete la cabecera es una tesela con el color del agente
- [x] ART-08 Imagen pura (capturas de Elias)
- [ ] ART-09 Alternar Interactivo/SVG: sin cambios, no se dispuso de un artefacto con ambas versiones
- [x] ART-10 / ART-11 Descargas inline y botón Ampliar
- [ ] ART-12 / ART-13 Iframe sandbox con altura automática y `data-theme` inyectado: no se tocó; la tabla `html_widget` se renderiza nativa, no se probó un iframe real
- [ ] ART-14 Fallback SVG saneado: sin cambios, no probado
- [x] ART-15 / ART-16 Modal ampliado (768×~518 → Ampliar → casi pantalla completa) con cabecera del agente en Visión y Juguete
- [x] ART-17 Cerrar con Esc, PNG y descarga
- [ ] ART-18 Fallback a HTML: sin cambios, no se forzó el error
- [ ] ART-19 Lightbox de imágenes Markdown: clase `md-lightbox` añadida; no se abrió en vivo
- [x] ART-20 ECharts nativo: paleta de serie desde `--chart-1..6`, ejes y leyenda por tema
- [ ] ART-21 / ART-25 Saneado de opciones y animación con reduced-motion: sin cambios
- [x] ART-22 / ART-23 Formato es-ES, unidad y valores en barras (se quitó el halo del texto en oscuros: `textBorderWidth:0`; también afecta a Teatro, mejora)
- [ ] ART-24 / ART-60 Exportar PNG y registro único del tema: no se descargó el PNG
- [x] ART-26 `DataChart` (paleta por tokens)
- [x] ART-27 … ART-32 MapLibre: ruta `--accent-amber`, origen/destino/parada desde tokens, popup, controles y atribución restilizados; cabecera, elevación y leyenda
- [ ] ART-29 / ART-33 / ART-34 Encuadre al redimensionar, fallback sin WebGL y controles: visto el encuadre y los controles; no se desactivó WebGL
- [x] ART-35 / ART-37 Mermaid (artefacto y bloque en Markdown)
- [ ] ART-36 Error de Mermaid: no se probó código inválido
- [x] ART-38 KPIs
- [x] ART-39 / ART-40 Widget tabla y «Copiar CSV»
- [x] ART-41 Diff de código (no usa `--code-bg`: colores +/- propios legibles)
- [ ] ART-42 Acciones del diff: botón visible; no se pulsó (el endpoint de prueba no existe)
- [x] ART-43 … ART-45 Análisis de Natalia (KPIs, pestañas, tablas, tokens `$c0…`)
- [x] ART-46 Captura del navegador
- [x] ART-47 … ART-49 GFM, tablas envueltas, bloques de código con copiar (cabecera legible sobre fondo oscuro)
- [ ] ART-50 … ART-54 Enlaces seguros, wikilinks, imágenes y audio Obsidian, comentarios `%%`: sin cambios de lógica, no se probaron todos en el chat
- [x] ART-55 / ART-56 Callouts (summary, warning, ian) con color por tipo y borde discontinuo para `ian`
- [ ] ART-57 `.chat-markdown` (en `index.css`, fuera de mi área): el color de la burbuja lo gestiona el shell
- [ ] ART-58 / ART-59 Formato es-ES y saneado de SVG: sin cambios

## Decisiones de diseño

- **Origen de cada nota**, siempre icono + texto (no solo color, por Mono): Tuya (lápiz, `--accent-amber`), Pedida (burbuja, `--ink-sky`), De Ian (destellos, `--ink-indigo`). Se calcula en `noteTone()` (`utils/notes.ts`): `_ian/` manda sobre el origen del frontmatter.
- El filtro «Pedidas» es un subconjunto de Personales y se sumó como chip propio; «Personales» y «Agénticas» siguen existiendo.
- Aviso «Zona automática de Ian» en lector/editor para cualquier nota de `_ian/`, sin bloquear la edición.
- Chips de carpeta (una fila con scroll) solo en Visión y Juguete; en Teatro se ocultan junto con las insignias de origen.
- Barra de edición (deshacer, rehacer, negrita, cursiva, título, lista, tarea, enlace, etiqueta) y conmutador Editar / Leer: usan solo comandos de CodeMirror y la prop `readOnly` existente; en Teatro también aparecen (adición pequeña). En móvil la barra se desplaza en horizontal con degradado.
- Colores de carpeta y grafo salen de tokens (`--chart-N`), con ranuras fijas por carpeta; el violeta de Ian (`--chart-3`) se evita para carpetas.
- Los nodos de Ian en el grafo llevan un anillo discontinuo; el halo del nodo usa `--artifact-canvas`.
- Artefactos: `data-agent` (nat/val/eli/ian) asigna `--ag-*` desde los `--mola-*`; en Juguete la cabecera es una tesela de color de agente con tinta del token.
- Mapa: popup, controles y atribución con tokens; en esquema oscuro los iconos de los controles se invierten.

## Conexión con el backend nuevo (restaurar · renombrar · mover)

- [x] **Restaurar esta versión** (`POST /api/notes/restore {path, commit}`) en cada entrada del historial salvo la actual («Versión actual»): confirmación en línea («Tu texto actual no se pierde: queda en el historial»), guarda antes lo pendiente del editor, recarga texto/hash/historial/lista y muestra el resultado (`noop` → «ya es la actual»). Los commits de restaurar se describen como «Restauró la versión abc1234».
- [x] **Renombrar…** y **Mover a carpeta…** en el menú «Más acciones» (`/api/notes/rename`, `/api/notes/move`): diálogo accesible (`ModalShell`: Esc, foco devuelto). Mover usa un selector con las carpetas existentes (`folders` de `GET /api/notes`) de **la misma zona** (nota tuya → carpetas tuyas; nota de `_ian/` → subcarpetas de `_ian/`; sin `_ian/Skills`, `_ian` raíz, `_templates`, `_assets` ni ocultas).
- [x] Errores del servidor mostrados en el diálogo con `role="alert"`: 409 → «Ya hay una nota con ese nombre…» (distinto texto en renombrar y en mover), 400/404 con el `detail` del servidor, 403 «origen no permitido».
- [x] Tras renombrar/mover: la nota abierta conserva su texto, cambia de ruta sin recargar, el hash `#/notas/<ruta>` se actualiza, se refrescan lista/mapa/grafo y relaciones, y un evento `ian:note-moved` hace que otra ventana de Notas abierta con la misma nota la siga.
- [x] **Zona de Ian**: las acciones se permiten (hoy esas notas se pueden editar) con el aviso «Zona automática de Ian…». **`_ian/Skills/`**: Renombrar, Mover y Restaurar desactivados con el mensaje «las skills solo las editas tú a mano en Obsidian» (comprobado con una nota simulada por `page.route`, no hay skills en el vault de demo).
- [x] Probado en vivo con una nota de prueba (creada y borrada, y retirada de `.trash`): restaurar v3→v2, renombrar (409 y éxito), mover a `Ideas`; Visión alba/medianoche, Juguete crema/tinta, Teatro; 1440 y 390.
- [ ] Mover entre zona tuya y zona de Ian no se ofrece (el backend lo rechaza fuera del agente). Renombrar notas sueltas en la raíz: el backend responde 400 y se muestra el mensaje.
- [ ] Renombrar no cambia un `title:` explícito del frontmatter (la lista muestra el título si existe): no probado con notas que lo tengan.
- Para probar en desarrollo hace falta reescribir `Origin` (el proxy de Vite da 403 en POST/PUT): con Playwright, `page.route` + `route.fetch({headers:{origin:'http://127.0.0.1:8800'}})` (`route.continue` con cabecera `origin` **no** basta).

## Peticiones a backend / otras áreas

- ~~Restaurar / renombrar / mover~~: **resuelto** (ver «Conexión con el backend nuevo»). Siguen pendientes: leer una versión antigua sin restaurarla (vista previa) y adjuntar.
- Backend: renombrar/mover **no reescribe los `[[enlaces]]`** de otras notas al nombre antiguo (comprobado: `[[zz prueba f3 renombrada]]` queda igual tras renombrar). El diálogo lo avisa; lo correcto sería reescribirlos en `rename_note`/`move_note`.
- `web/vite.config.ts`: el proxy usa `changeOrigin: true`, así que el navegador envía `Origin: localhost:5180` y el backend (`web_security.py`) responde 403 «Petición entre sitios bloqueada» a todo PUT/POST/PATCH/DELETE en desarrollo. En las pruebas se reescribió el `Origin` con `page.route`. Sugerencia: `changeOrigin: false` o permitir ese origen en desarrollo.
- `web/index.html` carga Google Fonts desde fuera (error de consola sin red; rompe la regla de no peticiones externas).
- Playwright y `/api/settings` son compartidos entre agentes: el diseño/tema puede cambiar a mitad de una prueba; se fijó el aspecto por pestaña propia.
