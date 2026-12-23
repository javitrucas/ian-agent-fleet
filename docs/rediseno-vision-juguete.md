# Rediseño: diseños «Visión» y «Juguete» en la app real

Estado: en ejecución (rama `feat/rediseno-vision-juguete`, sin push). Origen: demos aprobadas por Javi
(`design-demos/vision.html`, `design-demos/juguete.html`; v1 archivada en `design-demos/archive/`).

## Objetivo
Añadir **dos diseños nuevos** a la web real —**Visión** (cristal espacial, claro-primero) y **Juguete** (bento
cálido y divertido)— sin perder **ninguna** función de la app actual, y que Javi **elija diseño y tema en
Configuración**. El diseño actual («Teatro de Luz Íntimo») se conserva como tercera opción, `teatro`
(es el valor por defecto: nada cambia hasta que Javi elija otro).

Reglas: backend y APIs existentes no se rompen (solo se amplía `settings`); sin dependencias nuevas de producción
(ya hay React 18, Tailwind 4, lucide, CodeMirror, d3-force, echarts…); sin peticiones externas nuevas; rendimiento
razonable en móvil; `prefers-reduced-motion/transparency/contrast`; teclado y ARIA. Las molas siguen siendo SOLO
ojos y boca con luz.

## Contrato técnico (todos los agentes lo respetan)

### Atributos en `<html>`
| Atributo | Valores |
|---|---|
| `data-design` | `teatro` (actual) · `vision` · `juguete` |
| `data-theme` | teatro: `dark`, `light` · vision: `alba`, `medianoche`, `aurora`, `salvia` · juguete: `crema`, `tinta`, `caramelo`, `mono` |
| `data-skin` | opcional, `aero` · `dorfic`: **piel** sobre la estructura de Juguete (`data-design="juguete"`). Temas: aero `pradera`, `boreal`, `arrecife`, `abisal` · dorfic `estudio`, `acero` |
| `data-scheme` | `light` o `dark`: el esquema de color efectivo del tema. **Cualquier código que antes miraba `data-theme="light"` debe mirar `data-scheme`**; `useDocumentTheme()` devuelve el esquema. |

### Ajustes persistentes (backend)
`GET/PATCH /api/settings` gana `design` (validado) y `theme` pasa a validarse contra el mapa
`{design → temas válidos}`. Un diseño con tema ajeno cae al primer tema de ese diseño. Valor por defecto
`design=teatro`, `theme=dark`. Se guardan en el servidor (los comparten escritorio y móvil). Para evitar el
parpadeo al cargar, el último valor también se cachea en `localStorage` y se aplica antes del primer render.

### Tokens y CSS
- Los **tokens semánticos** existentes (`--bg-canvas`, `--text-primary`, `--glass-bg`, `--accent-amber`, … y las
  utilidades Tailwind `text-fg`, `bg-surface`, `border-line`…) son la base: cada tema los redefine entero.
- Tokens nuevos por diseño (los define la base, los usan todos): `--radius-tile`, `--radius-control`,
  `--shadow-tile`, `--shadow-float`, `--material-blur`, `--material-bg`, `--font-ui`, `--font-display`,
  `--font-mono`, `--mola-*` (cuerpo/ojos/boca por agente), `--motion-spring-*`.
- Los estilos específicos de un diseño viven en `web/src/styles/` (importados desde `index.css`):
  `tokens.css` (todos los temas), `design.vision.css`, `design.juguete.css`, y un parcial por área
  (`area.shell.css`, `area.stage.css`, `area.agents.css`, `area.life.css`, `area.notes.css`, `area.system.css`,
  `area.windows.css`) para que los agentes paralelos no editen el mismo archivo. Selector: `[data-design="vision"] …`.
- Prohibido hardcodear colores en componentes: usa tokens. Donde ya haya colores fijos, migrarlos a tokens.

### Navegación y rutas (`web/src/utils/route.ts`)
Páginas: `chat`, `agents`, `life`, `notes` (existentes) + `system` (nueva: «Sistema»). Los cajones existentes
(calendario, finanzas, avisos, tareas programadas, taller, backend, configuración, notas) se conservan; cada uno
podrá además **sacarse a una ventana flotante** (escritorio ≥ 1024 px). El menú de vistas y la barra móvil siguen
dando acceso a TODO lo que hoy es accesible.

### Ventanas flotantes
`WindowManager` (contexto + capa): `openWindow({ id, title, icon, content, defaultRect })`; arrastrar, redimensionar
(8 puntos), foco/apilado, minimizar (bandeja), imán a bordes, rect recordado en `localStorage`, hasta 5 a la vez,
springs interrumpibles. En móvil no existen: se mantiene el cajón/hoja actual.

## Qué cambia por diseño
| | Teatro (actual) | Visión | Juguete |
|---|---|---|---|
| Material | terciopelo/alabastro | cristal translúcido con blur y luz de borde | teselas opacas muy redondeadas |
| Nav escritorio | cabecera con pestañas | dock lateral flotante + píldoras | píldora superior de pestañas |
| Nav móvil | barra inferior | barra inferior de cristal | barra inferior flotante |
| Escena | molas orbitando | molas flotando, columna ≈ 36 % | molas flotando, reparto chat 5fr/7fr |
| Agentes (página) | triángulo/arco | lista de molas + detalle de cristal | bento rico por agente |
| Molas | actuales | volumen mate y luz suave | color pleno con borde de tinta |

## Fases
1. **Base** (secuencial): rama, backend `design/theme`, `data-design/theme/scheme`, tokens de los 10 temas,
   selector en Configuración, migración de `data-theme="light"` → `data-scheme`, esqueleto `styles/`, `build` verde.
2. **Áreas** (en paralelo, archivos disjuntos): (a) shell + escena + chat + molas; (b) página Sistema + avisos;
   (c) gestor de ventanas; (d) Agentes + detalle; (e) Hoy + Calendario + Finanzas (línea de tiempo del día);
   (f) Notas + Taller + Backend + Tareas programadas + Configuración (restyle).
3. **Integración y QA**: matriz de capturas (2 diseños × 4 temas × escritorio/móvil × páginas) contra el backend
   local con datos reales, inventario de funciones (`docs/rediseno-inventario.md`) marcado una a una, `tsc` +
   `vite build`, tests de backend, contraste AA, consola sin errores.
4. Documentación y entrega (sin commit/push salvo que Javi lo pida).

## Registro de decisiones
- El diseño actual se conserva (`teatro`) como opción y como red de seguridad.
- Diseño y tema se guardan en el servidor, no solo en el navegador.
- Sin dependencias nuevas: las ventanas, springs y gráficas son código propio.

## Estado final (2026-12-18)

- Visión y Juguete integrados en la app real; selector en Configuración → Apariencia (diseño + tema, guardado en servidor). Teatro sigue siendo el valor por defecto.
- Verificado: `tsc -b` OK, `npm run build` OK, suite completa 871 passed.
- Revisión visual en la app construida: Juguete Crema (Agentes, Hoy, Sistema) y Visión Alba/Medianoche (chat, Agentes móvil, Más, Configuración).
- Sin verificar con datos reales: turno de chat con estados thinking/speaking/swarm, micrófono/adjuntos/llamada, acciones destructivas de Sistema y cajones, crear/borrar eventos, conflictos de guardado en notas, iframes sandbox, Mermaid inválido.
- Pendientes conocidos: ventanas abiertas no se restauran tras recargar; Esc cierra cajón y ventana a la vez; sin maximizar; bandeja puede tapar mola; temas Visión aurora/salvia y Juguete caramelo/mono sin revisión visual de ventanas; contraste de OptionCard en 2 temas (~4.2–4.5:1); rename de notas no reescribe `[[enlaces]]`.

## Pieles Aero y DORFic
Dos diseños más en el selector (`aero` y `dorfic`, también en `_DESIGN_THEMES`), pero sin maquetación propia: en
`<html>` llevan `data-design="juguete"` + `data-skin`. Así heredan todas las reglas y ramas de JS de Juguete.
- CSS: `styles/skin.shared.css` (esqueleto común), `styles/design.aero.css`, `styles/design.dorfic.css`; se importan al
  final. Sus colores, en `tokens.css`.
- Fondo: `components/shell/SkinBackdrop.tsx`. Aero: paisaje fotográfico (`src/assets/aero-*.webp`), la cinta de color tras
  la cabecera y burbujas que estallan al tocarlas y salen al acabar un turno. DORFic: fondo luminoso
  (`src/assets/dorfic-*.webp`, generado) y un SVG de circuitos por los que corre un pulso mientras hay un turno en marcha.
- Aire de programa en directo (los cuatro temas de Aero): `styles/design.aero.show.css`, que va después de
  `design.aero.css`; cada tema solo cambia las variables `--ic-*`. La etiqueta «En directo» sale únicamente mientras Ian trabaja.
- `SkyLife.tsx`: globos de `pradera` y `boreal`. Animales, solo en los temas de agua. Fotos y
  licencias: `src/assets/props/CREDITOS.md`.
- `ShowRemote.tsx` + `utils/showSounds.ts`: mando de efectos (baile, aplausos, tachán, bocina), solo en escritorio. El
  sonido se sintetiza con WebAudio al pulsar; con la vida apagada o movimiento reducido suena, pero nada se mueve.
- Temas de agua (`arrecife`, `abisal`): `components/shell/AquaLife.tsx` mueve fotos recortadas de `src/assets/aqua/`
  (dominio público o CC0, ver su `CREDITOS.md`) en lienzos pequeños que ondulan el cuerpo. Tocar el agua echa comida,
  tocar un pez lo asusta y al acabar un turno salta un delfín. `--water` es la altura de la superficie en pantalla.
- Escritorio: chat y páginas llevan barra de título (`.skin-titlebar`); cerrar una página vuelve al chat y el botón del
  chat lo amplía. Tipografías del sistema, sin peticiones nuevas.
- En JS: `useAppearanceAttrs()` da `design` (estructura), `designId` (elegido) y `skin`.
