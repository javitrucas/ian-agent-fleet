# Ian · Flota de agentes personales

Asistente personal en Python: **Ian** hace el día a día él mismo con sus paquetes de
herramientas y delega los trabajos largos en un equipo pequeño. **Telegram** y una **web**
(React + FastAPI) como canales, y un **servidor MCP** para usarlo desde Claude Code u otros
clientes. Persistencia en **SQLite**, notas en un vault de **Obsidian** con respaldo en **Git**, y
todas las integraciones con modo simulador para probar a 0 €.

| Agente | Oficio | Qué hace |
| :--- | :--- | :--- |
| **Ian** | Asistente | Agenda y correo, notas y recordatorios, finanzas, memoria, Spotify y entrenos con sus propias herramientas; programa tareas y lanza subagentes en paralelo |
| **Natalia** | Analista de datos | pandas / scikit-learn / matplotlib en un proceso aislado; programa gráficas a medida y reparte varias en subagentes |
| **Elias** | Navegante | Lee páginas web y usa un navegador real (Chromium headless) hasta el paso de pago, nunca paga |
| **Valencia** | Ingeniero | Explica el repo y lanza tareas en ramas aisladas con tests, PR y CI |

**Paquetes de herramientas de Ian** (`src/agents/toolkits/`): `agenda` (Calendar, Gmail, tiempo,
mapas), `notas` (Obsidian, recordatorios), `finanzas` (Google Sheets), `memoria`, `musica`
(Spotify) y `entreno` (Garmin, Strava, gimnasio). El router rápido precarga los que necesita cada
mensaje y Ian carga otros con `cargar_herramientas`, así nunca ve más de unas 15–25 herramientas a
la vez (importante con modelos ligeros). Separar agentes solo compensa para trabajo largo,
paralelo o que conviene aislar: por eso solo quedan Natalia (código en sandbox), Elias (contenido
web no fiable) y Valencia (cambios de código en segundo plano).

La identidad de cada agente y el texto con el que Ian decide cuándo delegarle viven en
[`src/agents/fleet.yaml`](src/agents/fleet.yaml).

---

## Arquitectura

```text
Telegram ─┐                       ┌─ paquetes: agenda · notas · finanzas · memoria · musica · entreno
Web (SPA) ├─► Ian ────────────────┤─ equipo: Natalia (datos) · Elias (web) · Valencia (código)
MCP /mcp ─┘   router rápido        └─ subagentes en paralelo (lanzar_subagentes)
              + router de modelos (Gemini / Groq / OpenRouter, con cuota y presupuesto)
                      │
          SQLite (mensajes, auditoría, trazas, memoria, trabajos) · Vault Obsidian + Git
```

```text
src/
├── main.py                 # Entrypoint: Telegram + web + MCP + bucle de autonomía
├── factory.py              # Composition root (lo comparten todos los canales)
├── agents/                 # Ian, especialistas y fleet.yaml (definición declarativa)
├── core/                   # Router de modelos, memoria, confirmaciones, presupuesto, trazas…
├── tools/                  # Integraciones (Calendar, Gmail, Obsidian, Garmin, navegador…)
└── interfaces/             # telegram_bot.py, web_api.py, mcp_server.py, web_security.py
evals/                      # Evals de enrutado (CI) y de comportamiento en vivo
tests/                      # pytest
web/                        # React 18 + Vite + Tailwind
```

---

## Fiabilidad y seguridad

* **Las acciones destructivas o hacia fuera nunca las aprueba un modelo.** Borrar o mover eventos,
  enviar correos, lanzar o mergear tareas del Taller, borrar mazos o programaciones quedan
  pendientes hasta que tú las apruebas.
* **Defensa ante inyección de prompt.** Webs, resultados de búsqueda, correos y el navegador son
  contenido de terceros: se etiquetan como "no fiable" para el modelo y, en cuanto un turno los ha
  leído, crear eventos, programar tareas, guardar memoria o cambiar modelos también pasan a pedir
  tu aprobación. Leer sigue siendo libre.
* **Bandeja única de aprobaciones.** `/pendientes` en Telegram (o `GET /api/confirmations`)
  muestra todo lo que espera tu visto bueno, venga del canal que venga (web, Telegram o una tarea
  programada). Caducan a las `CONFIRMATION_TTL_HOURS` (24 h por defecto).
* **Trabajos en segundo plano duraderos.** Se registran en SQLite: si el servicio se reinicia (por
  ejemplo en un despliegue) te avisa de qué tareas se interrumpieron, en lugar de perderlas en silencio.
* **Política central de herramientas** (`src/core/tool_policy.py`): cada herramienta declara su efecto
  (leer, escribir reversible/irreversible, hacia fuera…) y un test falla si añades una sin clasificar.
  Tras leer contenido no fiable, las escrituras persistentes piden tu aprobación, y el resumen de la
  aprobación te dice de dónde salió cada argumento sospechoso.
* **Registro de acciones y `/deshacer`.** Cada escritura de Ian queda en un registro encadenado por hashes
  (`GET /api/actions`, `/api/actions/verify`); `/deshacer [id]` revierte eventos, recordatorios, gastos y notas.
* **Permisos permanentes acotados** (`/permisos`, `/api/grants`): solo tú los creas, solo para herramientas
  reversibles, con caducidad (máx. 30 días) y tope diario; nunca se aplican en un turno contaminado.
* **Cancelación real y límites de RAM:** los trabajos en segundo plano usan un pool acotado
  (`MAX_BACKGROUND_JOBS`, `MAX_PARALLEL_SUBAGENTS`); cancelar uno detiene su bucle y el de sus subagentes.
* **Docker:** healthcheck, `no-new-privileges`, logs rotados y, dentro del montaje del repo que usa
  Valencia, `.env`, `credentials/`, `data/` y el vault quedan ocultos.

## Coste

* **Presupuesto diario** (`DAILY_BUDGET_USD`): aviso por Telegram al 80 %, y al 100 % la flota pasa
  a usar solo modelos gratuitos hasta el día siguiente. `/gasto` (o `GET /api/budget`) muestra el
  gasto estimado de hoy por agente.
* El router de modelos elige antes de cada turno el modelo gratuito o barato con cuota viva y hace
  fallback automático entre proveedores.

## Memoria

* **Preferencias y hechos** (paquete `memoria`) en SQLite + notas atómicas en `_ian/Memoria/`. Los embeddings
  se cachean en SQLite y la búsqueda recorre todos los hechos.
* **Memoria episódica:** cada noche se escribe un resumen del día en `_ian/Diario/`; Ian responde
  "¿qué hicimos la semana pasada?" a partir de esos resúmenes (`recall_recent_days`).
* **Consolidación nocturna:** los hechos casi duplicados se fusionan (sin borrar historial); cada fusión
  queda registrada y se puede deshacer (`GET /api/memory/merges`).
* **Búsqueda híbrida** (modo `transactiva`): FTS5/BM25 + embeddings fusionados con RRF, sin dependencias nuevas.
  Los hechos y reglas tienen vigencia: lo nuevo sustituye a lo viejo sin borrarlo, y una contradicción con algo
  que dijiste tú queda como `conflict` en lugar de pisarlo. Detalle en `docs/memoria.md`.

## Proactividad

* **Briefing matinal** (diario) y **revisión semanal** (domingo 20:00): son tareas programadas
  normales, editables o borrables desde la web o pidiéndoselo a Ian.
* Avisos de recordatorios, entrenos nuevos, conflictos de tiempo y correos importantes.
* **Gastos de Apple Pay**: una automatización «Transacción» de Atajos (iOS) envía cada pago a
  `POST /api/shortcuts/payment` con `Authorization: Bearer <WEB_AUTH_TOKEN>` y el cuerpo JSON
  `{"merchant": "…", "amount": "12,50 €", "card": "Revolut", "name": "…", "date": "<ISO 8601, opcional>"}`.
  Cada noche (`EXPENSES_CHECK_TIME`, 21:30 hora local por defecto; `off` lo desactiva) Ian compara
  los pagos del día con la hoja: si faltan, deja una aprobación en el chat con las filas propuestas
  (categoría y método deducidos del histórico) y te avisa; si no apuntaste nada, te lo recuerda.
  En el chat también vale «apunta 12 € del súper con Revolut».

## Observabilidad y evals

* Cada turno guarda una traza (enrutado, llamadas al LLM, herramientas, tokens, latencia) que se ve
  en la web. Con `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY` y `LANGFUSE_SECRET_KEY` se exporta además a
  **Langfuse** por OpenTelemetry.
* **Evals de enrutado** (`python -m evals.routing`): 49 peticiones reales con su destino correcto.
  Corren en CI: un cambio que mande algo al agente equivocado no pasa.
* **Evals en vivo** (`python -m evals.live [--case id] [--judge]`): la flota completa con tu LLM real,
  todas las integraciones simuladas y los datos en una carpeta temporal (no toca tu calendario,
  correo, vault ni base de datos). Comprueba agentes, herramientas, acciones prohibidas y
  confirmaciones; `--judge` añade una nota de un juez LLM. Informe en `evals/results/`.

## Usar la flota desde Claude Code u otro cliente MCP

La web expone un servidor MCP en `/mcp` protegido con el mismo token:

```bash
claude mcp add --transport http ian http://localhost:8000/mcp \
  --header "Authorization: Bearer $(cat data/web_auth_token)"
```

Herramientas: `ask_ian`, `list_agents`, `search_memory`, `recall_recent_days`,
`list_pending_approvals` y `get_spend_today`. Aprobar acciones **no** está expuesto: eso solo lo
haces tú en Telegram o en la web.

## Atención, compromisos y capacidades

* **Atención:** cada aviso proactivo tiene urgencia P1–P4. Fuera de `QUIET_HOURS` solo suenan P1/P2 con tope
  `MAX_PUSH_PER_DAY`; el resto va a la bandeja y a un resumen (`DIGEST_TIMES`). Se deduplica, se puede
  posponer (`POST /api/notifications/{id}/snooze`) y valorar (`/feedback`). Estado en `GET /api/attention`.
* **Compromisos:** lo que prometes («te lo mando el viernes») y lo que promete Ian se guardan y aparecen en
  su contexto hasta que se cierran (`/api/commitments`).
* **Skills** (`SKILL.md` en `<vault>/_ian/Skills/`) y **servidores MCP externos** (`data/mcp_servers.json`,
  con huella SHA-256 de cada herramienta y aprobación humana). Guía y ejemplos: `docs/mcp-y-skills.md`.
* Plan y decisiones de diseño: `docs/plan-agentic-os.md`.

## Comandos de Telegram

`/help`, `/status`, `/pendientes`, `/gasto`, `/cuota`, `/memoria`, `/aprender`, `/voz`, `/repaso`, `/deshacer`, `/permisos`, `/clear`.

---

## Modelos IA

* **Por qué usa `GEMINI_API_KEY` dentro del contenedor:** Los modelos del entorno de escritorio de T3 Code / Antigravity (`gemini-4-hydrogen`, etc.) pertenecen a la sesión local del IDE y no exponen un endpoint externo que un contenedor Docker/Podman aislado pueda consumir sin clave. Por eso el contenedor utiliza el SDK oficial `google-genai` con `GEMINI_API_KEY` de **Google AI Studio**.
* **Modelo más barato configurado por defecto:** `gemini-3.1-flash-lite` (el modelo activo más económico de la familia Flash-Lite — ~$0.25 / 1M tokens de entrada y $1.50 / 1M de salida, con **tier gratuito** en Google AI Studio). *(Nota: `gemini-2.5-flash-lite` fue retirado para claves nuevas de AI Studio; también puedes usar `gemini-3.5-flash-lite` si lo prefieres).*
* **Protecciones anti-sobrecoste integradas:**
  * `MAX_OUTPUT_TOKENS=1024`
  * `MAX_HISTORY_MESSAGES=12`
  * `MAX_TOOL_ITERATIONS=24`
  * `THINKING_BUDGET=0`
  * `USE_MOCK_LLM=true`: permite probar toda la flota (Telegram + SQLite + Obsidian + Git + simulador Calendar/Sheets) con **coste $0** antes incluso de introducir una API key.

---

## Configuración inicial

1. **Copia el archivo de entorno:**
   ```bash
   cp .env.example .env
   ```
   *(En PowerShell: `Copy-Item .env.example .env`)*

2. **Edita `.env` con tus datos mínimos para arrancar la demo:**
   * `TELEGRAM_BOT_TOKEN`: créalo hablando con `@BotFather` en Telegram.
   * `TELEGRAM_ALLOWED_USER_ID`: tu ID numérico de usuario (puedes consultarlo con `@userinfobot`). Cualquier mensaje de otro usuario será ignorado silenciosamente.
   * `GEMINI_API_KEY`: consíguela gratis en [Google AI Studio](https://aistudio.google.com/) (o pon `USE_MOCK_LLM=true` si quieres probar primero sin API key). Ya viene configurado por defecto con `gemini-3.1-flash-lite`.
   * Deja `USE_MOCK_GOOGLE=true` para probar inmediatamente con datos ficticios realistas de calendario y gastos.
   * `WEB_AUTH_TOKEN`: si lo dejas vacío se genera uno al arrancar y se guarda en `data/web_auth_token`. Abre la web una vez con `http://localhost:8000/?token=<ese valor>`. `WEB_AUTH_TOKEN=off` la deja abierta (solo en una red de confianza).

---

## Comandos para levantarlo con Docker

```bash
# 1. Construir e iniciar en segundo plano
docker compose up -d --build

# 2. Ver logs en tiempo real
docker compose logs -f agent-fleet

# 3. Detener el contenedor
docker compose down
```

---

## Comandos para levantarlo con Podman

```bash
# 1. Construir e iniciar en segundo plano (usando podman compose)
podman compose up -d --build

# Alternativa si usas podman-compose independiente:
# podman-compose up -d --build

# 2. Ver logs en tiempo real
podman compose logs -f agent-fleet

# 3. Detener el contenedor
podman compose down
```

> **Nota para Linux con SELinux activo (Fedora / RHEL):** si Podman bloquea la escritura en los volúmenes locales, añade `:Z` al final de cada volumen en `docker-compose.yml` (`./vault_demo:/app/vault_demo:Z`, `./data:/app/data:Z`, `./credentials:/app/credentials:ro,Z`).

---

## Cómo activar Google Calendar y Google Sheets reales (`USE_MOCK_GOOGLE=false`)

1. Crea una **Service Account** en Google Cloud Console con acceso a:
   * Google Calendar API
   * Google Sheets API
2. Descarga el JSON de la Service Account y guárdalo como `./credentials/service_account.json`.
3. Comparte tu calendario y tu hoja de gastos con el email de la Service Account. En la hoja de gastos hace falta permiso de **Editor** para que Ian pueda apuntar gastos (las lecturas siguen usando el scope `spreadsheets.readonly`; el scope completo solo se pide al añadir filas al final, nunca se modifican ni borran filas). Con permiso de **Lector** todo funciona salvo apuntar gastos.
4. En `.env`, configura:
   ```dotenv
   USE_MOCK_GOOGLE=false
   GOOGLE_CREDENTIALS_PATH=/app/credentials/service_account.json
   GOOGLE_CALENDAR_ID=tu_email_o_id_de_calendario
   EXPENSES_SHEET_ID=id_de_tu_google_sheet
   EXPENSES_SHEET_RANGE=Gastos!A1:F200
   ```
5. Reinicia el servicio (`docker compose restart` o `podman compose restart`).

---

## Qué ocurre al arrancar por primera vez

1. Si `./vault_demo` está vacío, el sistema crea automáticamente:
   * `00_Inbox/`
   * `01_Proyectos/`
   * `02_Areas/` (`Finanzas.md`, `Salud.md`, `Hogar.md`, `Aprendizaje.md`)
   * `03_Diario/`
   * `_templates/nota_base.md` (frontmatter YAML con `tags`, `updated`, `summary`)
   * Inicializa Git (`git init`) y realiza el commit inicial.
2. Puedes abrir `./vault_demo` directamente con Obsidian desde tu ordenador mientras el contenedor lo lee y edita: antes de cada creación o modificación, el Agente Bibliotecario ejecuta automáticamente `git add . && git commit` dentro del vault para proteger tus cambios manuales.
3. Toda la conversación, los agentes delegados, las herramientas ejecutadas y el consumo de tokens quedan auditados en `./data/demo.db`.

---

## Cómo usar tu suscripción Antigravity Pro (`agy` CLI) desde Docker ($0 de API)

El contenedor Docker usa por defecto `GEMINI_API_KEY` (Google AI Studio). Si quieres que Ian, Valencia o cualquier especialista utilice la cuota de tu cuenta **Google AI Pro** mediante el binario oficial `agy` (sin extraer ni copiar tokens OAuth):

1. Instala la CLI oficial en Windows (una única vez) y autentícate en el navegador:
   ```powershell
   irm https://antigravity.google/cli/install.ps1 | iex
   agy
   ```
2. Arranca el puente local en Windows:
   ```powershell
   .\scripts\start_agy_bridge.ps1
   ```
3. En la Web App (`http://localhost:8000`), abre **Configuración → Modelos por Agente** y pulsa **`✨ Antigravity Pro (Carbon + Hydrogen)`** (o elige `agy-cli/gemini-4-carbon-low`, `agy-cli/gemini-4-neon-low`, `agy-cli/gemini-4-hydrogen-low` o `agy-cli/default` en el agente que prefieras). Si el puente no está encendido, la flota hace fallback automático a `gemini-3.1-flash-lite`.
