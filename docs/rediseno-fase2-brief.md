# Fase 2 — reglas comunes para los agentes de área

Proyecto: rediseño de la web de Ian con dos diseños nuevos (Visión, Juguete) que conviven con el actual (Teatro).
Rama `feat/rediseno-vision-juguete` en `/Users/javier_trujillo/.t3/worktrees/ian-agent-fleet/t3-1e8e0658`.

## Lee antes de tocar nada
1. `docs/rediseno-vision-juguete.md` (contrato técnico: atributos `data-design/theme/scheme`, tokens, `web/src/styles/`).
2. `docs/rediseno-inventario.md`: SOLO las secciones de tu área. **Ninguna función de tu área puede perderse.**
3. `web/src/utils/design.ts`, `web/src/styles/*` (la base ya hecha: 10 temas, tokens, estilos base por diseño).
4. Las demos aprobadas como referencia visual y de comportamiento: `design-demos/vision.html` y
   `design-demos/juguete.html` (sírvelas en `http://127.0.0.1:8900/vision.html` y `/juguete.html`; mira su CSS/JS y
   sus capturas en `design-demos/shots/*-v2/`). Son la verdad de *cómo debe verse y sentirse*; el código real de
   `web/src` es la verdad de *qué funciones existen*. Las demos son datos simulados: aquí todo va con las APIs reales.
5. Skills: `~/.claude/skills/impeccable/reference/craft-floor.md` (suelo de calidad y prohibiciones),
   `~/.claude/skills/apple-design/SKILL.md`, `~/.claude/skills/mobile-native/SKILL.md`.

## Reglas de trabajo (varios agentes editan a la vez el mismo árbol)
- **Solo editas los archivos de tu área** (lista en tu encargo). Tu CSS va en tu parcial `web/src/styles/area.<tu-área>.css`
  (selectores `[data-design="vision"] …` / `[data-design="juguete"] …`); no edites `tokens.css`, `design.*.css` ni
  `index.css` salvo un cambio mínimo imprescindible que describirás en tu informe. Si necesitas algo de otra área
  (un token nuevo, una prop), **no lo toques**: descríbelo en tu informe (sección «Peticiones a otras áreas»).
- Si `tsc` falla por archivos que no son tuyos (otro agente está a mitad de edición), espera 1–2 min y reintenta; nunca
  los arregles tú.
- **El diseño `teatro` debe seguir funcionando igual** (las reglas nuevas van acotadas por `data-design`).
- **Los dos diseños nuevos son obligatorios**, cada uno con su carácter (ver tabla del plan). Los 4 temas de cada uno
  deben verse bien (usa tokens; nada de colores fijos).
- Sin dependencias nuevas, sin peticiones externas, sin fuentes web. Español de España. Accesibilidad: foco visible,
  teclado, ARIA, `prefers-reduced-motion/transparency/contrast`, objetivos táctiles ≥ 44 px en móvil.
- No hagas `git commit/push/stash/checkout`. No reinicies ni pares el backend (`http://127.0.0.1:8800`, datos reales
  copiados; auth desactivada) ni el dev server de Vite (`http://localhost:5180`, con recarga en caliente y proxy `/api`).
  Para cambiar de diseño/tema en pruebas: `curl -X PATCH http://127.0.0.1:8800/api/settings -H 'content-type: application/json'
  -d '{"design":"vision","theme":"alba"}'` (o desde Configuración). Si cambias el backend de tu área (solo si es
  imprescindible y lo pide tu encargo), añade tests; el backend local no recarga solo: pide el reinicio en tu informe.
- **Verificación obligatoria**: con Playwright (ToolSearch «playwright») contra `http://localhost:5180`, a 1440×900 y
  390×844, en **ambos diseños nuevos con al menos 2 temas cada uno + teatro**, con datos reales. Mira las capturas
  (Read) y corrige lo roto. Consola sin errores. Capturas en `design-review/fase2/<tu-área>/` (no versionado).
  Pantallas largas: comprueba desbordes, texto cortado, solapes y contraste AA.
- Calidad: lo que no sea tuyo no lo rompas; `cd web && npx tsc -b` verde al terminar (si hay errores ajenos, dilo).
- Entrega además `docs/rediseno-qa/<tu-área>.md`: tu lista de ítems del inventario con `[x]`/`[ ]` y una frase por cada
  uno que **no** pase (y por qué), y las decisiones de diseño relevantes.

## Informe final (máx. 250 palabras)
Qué hiciste · archivos tocados · cómo probar · qué falta o falla (honesto) · peticiones a otras áreas ·
cambios imprescindibles fuera de tu área (si los hubo).
