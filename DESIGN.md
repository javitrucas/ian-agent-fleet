---
name: Ian — Teatro de Luz Íntimo
description: Sistema visual cálido y escénico para la flota de agentes personales de Ian en escritorio y móvil.
colors:
  amber-spotlight: "#e89b48"
  terracotta-warm: "#df6c4f"
  velvet-charcoal: "#100f14"
  stage-surface: "#18161e"
  ivory-ink: "#f6f1e7"
  stone-muted: "#b9b0a2"
  alabaster-ground: "#f7f4ee"
  charcoal-ink: "#1c1917"
  emerald-savings: "#34d399"
  sky-calendar: "#60a5fa"
typography:
  display:
    fontFamily: "Fraunces, Georgia, serif"
    fontSize: "1.5rem"
    fontWeight: 500
    lineHeight: 1.2
    letterSpacing: "-0.02em"
    fontVariation: '"opsz" 32'
  headline:
    fontFamily: "Fraunces, Georgia, serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.015em"
  body:
    fontFamily: "Plus Jakarta Sans, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.6
    letterSpacing: "0em"
  label:
    fontFamily: "Plus Jakarta Sans, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: "0.02em"
  mono:
    fontFamily: "JetBrains Mono, ui-monospace, monospace"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: "0em"
    fontFeature: '"tnum" 1'
rounded:
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
  pill: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
  xl: "32px"
components:
  button-primary:
    backgroundColor: "rgba(232, 155, 72, 0.2)"
    textColor: "#fde68a"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "10px"
  button-chip:
    backgroundColor: "rgba(24, 22, 30, 0.8)"
    textColor: "#b9b0a2"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "6px 14px"
  stage-card:
    backgroundColor: "{colors.stage-surface}"
    textColor: "{colors.ivory-ink}"
    rounded: "{rounded.xl}"
    padding: "20px"
  composer-input:
    backgroundColor: "rgba(24, 22, 30, 0.8)"
    textColor: "{colors.ivory-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.pill}"
    padding: "8px 12px"
---

# Design System: Ian — Teatro de Luz Íntimo

## Overview

**Creative North Star: "Teatro de Luz Íntimo"**

La interfaz convierte una flota de siete agentes personales en una habitación cálida y viva: quien te atiende ocupa un foco direccional central bajo luz ámbar mientras los seis especialistas restantes descansan en arco alrededor, atentos y reaccionando con física de muelle natural. Los resultados visuales (gráficas HTML/SVG, tarjetas de agenda y finanzas) cobran vida en escena junto al agente en lugar de quedar ocultos en ventanas frías.

El tono rehúye el cristal cian-violeta genérico de los paneles de IA y prioriza la cercanía humana, la lectura sin ruido y la claridad operativa tanto en escritorio como en móvil.

**Key Characteristics:**
- Escenario dominante centrado con luz radial cálida sobre terciopelo carbón en modo oscuro y alabastro cálido en modo claro.
- Siete avatares "mola" minimalistas definidos únicamente por ojos y boca luminosos con personalidad cinética propia por oficio.
- Cabecera discreta con un único botón desplegable compacto arriba a la derecha para abrir bajo demanda Calendario, Notas, Finanzas, Backend y Configuración.
- Tipografía editorial (`Fraunces`) reservada para la presencia humana (saludo, nombres en escena y títulos de notas/paneles) combinada con `Plus Jakarta Sans` operativa y `JetBrains Mono` tabular.

## Colors

Paleta cálida construida alrededor del terciopelo oscuro, el papel alabastro y la luz de foco ámbar, dejando que cada especialista conserve un color propio suave en su halo y ficha.

### Primary
- **Ámbar de Foco** (`#e89b48`): Ilumina el escenario principal, el foco activo de Ian, el estado de escucha/llamada, los anillos de foco teclado y el botón de envío.
- **Terracota Cálida** (`#df6c4f`): Aporta calidez secundaria en el halo ambiental, barras diarias de gasto y acentos de Natalia.

### Secondary
- **Esmeralda de Ahorro** (`#34d399`): Reserva semántica para métricas positivas de ahorro/inversión, días sin gasto y confirmación de acciones.
- **Azul Secretaría** (`#60a5fa`): Identidad visual de Claudia en calendario, eventos y su órbita.

### Neutral
- **Terciopelo Carbón** (`#100f14`): Lienzo principal en modo oscuro.
- **Superficie de Escena** (`#18161e`): Fondo base de selectores, tarjetas elevadas y barra flotante en modo oscuro.
- **Tinta Marfil** (`#f6f1e7`): Texto principal y mirada de Ian en reposo.
- **Piedra Cálida** (`#b9b0a2`): Texto secundario, etiquetas de profesión y ejes de gráficas.
- **Alabastro Cálido** (`#f7f4ee`) y **Tinta Carbón** (`#1c1917`): Equivalentes de lienzo y texto principal en modo claro.

### Named Rules
**The One Spotlight Rule.** Solo el agente activo en el centro recibe luz de foco plena; los seis especialistas del arco mantienen opacidad y escala contenidas hasta recibir foco o pasar el puntero.
**The High-Contrast Alabaster Rule.** En modo claro, los orbes conservan núcleo oscuro (`rgba(20, 18, 25, 0.92)`) para que los ojos luminosos mantengan contraste superior a 10:1, mientras textos y gráficas cambian a tintas oscuras (`>= 4.5:1`).

## Typography

**Display Font:** `Fraunces` (fallback `Georgia, serif`)
**Body Font:** `Plus Jakarta Sans` (fallback `system-ui, sans-serif`)
**Label/Mono Font:** `JetBrains Mono` (fallback `ui-monospace, monospace`)

**Character:** La combinación une la calidez humana y literaria de `Fraunces` (opsz 32) en saludos, nombres propios y cuaderno de notas con la nitidez geométrica de `Plus Jakarta Sans` en controles y `JetBrains Mono` con `tabular-nums` en importes y telemetría.

### Hierarchy
- **Display** (`500`, `1.5rem`, `line-height: 1.2`, `tracking: -0.02em`): Saludo contextual en escena y título principal de nota.
- **Headline** (`600`, `1.125rem`, `line-height: 1.3`): Cabeceras de drawers (`Calendario`, `Notas`, `Finanzas`, `Backend`, `Configuración`) y nombres de agentes en placa principal.
- **Body** (`400`, `0.875rem`, `line-height: 1.6`, medida `65ch` en lectura): Mensajes de conversación, input principal y contenido Markdown de notas.
- **Label** (`500`, `0.75rem`, `line-height: 1.4`): Chips rápidos, botones de acción y cabeceras de KPI.
- **Mono** (`500`, `0.75rem`, `tabular-nums`): Importes en euros, horas de calendario, porcentajes vs. media histórica y conteo de tokens.

### Named Rules
**The Editorial Reserve Rule.** `Fraunces` aparece únicamente en momentos humanos y cabeceras de sección; nunca en etiquetas de formulario, botones densos ni cifras tabulares.

## Layout

Viewport completo (`100dvh`, `overflow: hidden`) dividido en tres bandas claras con `env(safe-area-inset-*)`: cabecera discreta superior (`padding: 16px 24px`), escenario central flexible y barra flotante inferior (`max-width: 768px`) con chips rápidos y conversación colapsable.

Cuando aparece un artefacto interactivo en escena (`StageArtifactCard`), el escenario pasa en escritorio (`lg:`) a dos columnas (`0.9fr / 1.15fr`) y colapsa los 6 especialistas perimetrales a una tira compacta bajo el protagonista para evitar cualquier solapamiento. En móvil (`< 768px`), los especialistas se ordenan siempre en píldoras compactas bajo Ian.

Los drawers laterales (`Calendario`, `Notas`, `Finanzas`, `Backend`, `Configuración`) deslizan desde el borde derecho (`max-width` de `xl` a `5xl` según densidad) con desplazamiento interno contenido (`overscroll-behavior: contain`).

## Elevation & Depth

Sistema por capas tonales translúcidas (`backdrop-filter: blur(18px–22px)`) combinadas con bordes hairline de baja opacidad (`1px solid var(--glass-border)`) y luz ambiental radial sin sombras duras.

### Shadow Vocabulary
- **Luz de Foco Escénica** (`0 12px 38px <agentColor>38`): Resplandor suave bajo el orbe protagonista en reposo o activo.
- **Superficie Elevada** (`shadow-2xl` nativa de contenedor sobre backdrop difuminado): Reservada exclusivamente a drawers, menú desplegable, tarjeta de artefacto y modales.

### Named Rules
**The No Hard-Shadow Rule.** Las superficies de trabajo descansan en planos limpios con borde `1px`; la profundidad nace de la luz radial del agente y del desenfoque del plano superior, nunca de sombras desplazadas rígidas.

## Shapes

Lenguaje orgánico y táctil: círculos perfectos (`9999px`) para los orbes y sus halos, cápsulas completas (`9999px`) para chips, barra de entrada y botones de cabecera, y radios suaves (`16px` a `24px`) para tarjetas de datos, paneles de chat, drawers y modales.

## Components

### Buttons
- **Shape:** Cápsula completa (`9999px`) en barra inferior/cabecera o esquinas redondeadas (`12px`) dentro de formularios y tablas.
- **Primary:** Fondo ámbar translúcido (`rgba(232, 155, 72, 0.2)`), texto marfil/ámbar (`#fde68a`) y borde fino (`rgba(232, 155, 72, 0.35)`).
- **Hover / Focus / Active:** Escala de pulsación `.pressable` (`scale(0.97)` en `150ms cubic-bezier(0.23, 1, 0.32, 1)`) y anillo `focus-visible:ring-2` en ámbar; nunca `transition: all`.

### Chips
- **Style:** Fondo `var(--glass-bg)`, borde `1px solid var(--glass-border)`, texto `0.75rem`, padding `6px 14px`.
- **State:** Al pasar el puntero ilumina el borde hacia ámbar cálido (`rgba(232, 155, 72, 0.4)`).

### Cards / Containers
- **Corner Style:** `16px` para subtarjetas KPI y listas; `24px` para `StageArtifactCard` y modales.
- **Background:** `var(--glass-bg)` o `var(--drawer-bg)` con borde `1px solid var(--glass-border)`.
- **Internal Padding:** `16px` (`p-4`) en KPIs y tarjetas compactas; `20px–24px` (`p-5`/`p-6`) en paneles de gráficas y modales.

### Inputs / Fields
- **Style:** Campo principal transparente dentro de cápsula flotante (`rgba(24, 22, 30, 0.8)`), borde `1px` y placeholder en piedra cálida.
- **Focus:** El contenedor padre ilumina su borde con `:focus-within` en ámbar suave sin recargar el texto.

### Navigation
- **Style:** Botón único compacto arriba a la derecha (`LayoutGrid` + `ChevronDown`) que abre un menú desplegable anclado (`transform-origin: top right`, `160ms var(--ease-out)`) con navegación completa por teclado (`ArrowUp`/`ArrowDown`/`Home`/`End`/`Esc`).

### Signature Component: Organic Mola Avatar (`IanFace`)
Siete avatares SVG animados en tiempo real mediante curvas Bézier orgánicas (solo ojos y boca sobre núcleo oscuro con luz de foco): siguen el cursor con física de muelle (`stiffness`/`damping`), reaccionan a la energía de voz del micrófono en llamadas y se detienen en poses estáticas expresivas cuando `prefers-reduced-motion: reduce` está activo.

## Do's and Don'ts

### Do:
- **Do** mantener los avatares minimalistas con **solo ojos, boca y luz** (sin cuerpos, pupilas rígidas ni extremidades).
- **Do** respetar el botón desplegable compacto arriba a la derecha para abrir las vistas secundarias bajo demanda.
- **Do** usar `transform` y `opacity` con las curvas `--ease-out` (`cubic-bezier(0.23, 1, 0.32, 1)`) y `--ease-drawer` (`cubic-bezier(0.32, 0.72, 0, 1)`), manteniendo `prefers-reduced-motion` funcional.
- **Do** desplegar las visualizaciones HTML/SVG generadas en `StageArtifactCard` directamente sobre la escena antes de pasar a pantalla completa.

### Don't:
- **Don't** poblar la cabecera superior con múltiples pestañas o botones sueltos para cada drawer.
- **Don't** introducir `setState` dentro de bucles `requestAnimationFrame` (ni para voz, ni para parpadeo, ni para seguimiento ocular).
- **Don't** usar `transition: all` ni animar `width`/`height` en barras o modales.
- **Don't** introducir textos ni nombres inventados fuera de los 7 agentes definidos en `PRODUCT.md`.
