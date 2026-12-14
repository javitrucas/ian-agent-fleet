# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Una sola persona (Javi), propietario de la flota. Usa la web a medias entre ordenador y móvil; Telegram es el canal donde vive toda la funcionalidad del día a día, y la web es el lugar donde **ver** a los agentes, hablar con ellos (texto o llamada de voz) y revisar los paneles con calma.

## Product Purpose

Ian es un orquestador personal que delega en seis especialistas (agenda, notas, finanzas, ingeniería, gráficos, memoria). La web convierte esa flota en una presencia: los agentes se ven vivos, reaccionan, hablan con voz en español de España y muestran su trabajo. Éxito = que abrir la web se sienta como entrar en una habitación donde tu equipo te está esperando, no como abrir un panel de administración.

## Positioning

Una flota de agentes con cuerpo propio: cada especialista tiene cara, voz, oficio y forma de moverse, y quien está trabajando ocupa el centro mientras el resto espera alrededor. Los resultados (gráficas, visualizaciones HTML/SVG) aparecen en escena, vivos e interactivos, como algo que el agente te enseña.

## Operating Context

- Escritorio: pestaña abierta mientras trabaja; móvil: consultas rápidas y llamadas de voz.
- Telegram cubre todas las funciones; la web no debe ser imprescindible para ninguna tarea, pero sí la experiencia más rica.
- Flujo en escena: el agente que habla en el centro, el resto orbitando y esperando al fondo; desplegables/paneles para Calendario, Notas, Finanzas, Backend y Configuración.
- Las gráficas e imágenes generadas (HTML, SVG) deben verse en pantalla de forma interactiva y viva, no solo como un adjunto.
- Modo llamada manos libres con detección de voz (VAD).

## Capabilities and Constraints

- Frontend: React 18 + Vite + Tailwind v4, servido por FastAPI desde `web/dist` dentro de Docker. Backend y APIs (`/api/*`) no se tocan en el rediseño.
- Agentes: Ian (Orquestador), Claudia (Secretaria · calendario), Aitor (Bibliotecario · Obsidian), Jaime (Economista · finanzas; solo añade gastos nuevos), Valencia (Ingeniero), Natalia (Grafista · visualizaciones), Maia (Memoria · preferencias).
- Estados del avatar: idle, listening, thinking, speaking, error.
- Datos: Google Calendar / Google Sheets reales o simulador; vault de Obsidian con Git.

## Brand Commitments

- Los agentes hablan en **español de España**, con voz.
- **Nombres y profesiones** de los agentes son fijos.
- Los agentes son **"molas" minimalistas: solo ojos y boca, con luz**; minimalistas pero con personalidad propia (cada uno se mueve y gesticula distinto). No añadir cuerpos, extremidades ni rasgos extra.
- Colores por agente y el resaltado "ia/ai" en los nombres **no** son vinculantes (libres para rediseñar).

## Evidence on Hand

- Datos reales o simulados vía API: eventos de calendario, notas del vault, dashboard de finanzas (KPIs, Sankey, timeline diario, categorías, ritmo semanal, `recent_transactions`), telemetría de tokens/coste por agente, preferencias aprendidas.
- No existen testimonios, métricas de uso ni claims comerciales: no inventarlos.

## Product Principles

1. Presencia antes que panel: la escena de los agentes es la portada; los datos se abren a demanda.
2. Cada agente es alguien: misma familia visual (mola de ojos y boca con luz), carácter propio en movimiento y voz.
3. El trabajo se enseña, no se adjunta: lo que genera un agente aparece en escena y se puede tocar.
4. Cercanía sin ruido: cálido y humano, pero sin decorar por decorar; el movimiento siempre comunica estado.
5. Telegram hace, la web enseña: nunca bloquear una tarea a la web.

## Accessibility & Inclusion

Respetar `prefers-reduced-motion` (los agentes siguen expresando estado sin desplazamientos), contraste AA en claro y oscuro, navegación por teclado completa y estados anunciados a lectores de pantalla.
