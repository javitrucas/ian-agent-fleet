# Flota de Agentes Personales (Iteración 1 — Demo Local Contenerizada)

Demo local 100 % contenerizada (**Docker** o **Podman** indistintamente) de una flota de agentes personales en Python con interfaz única por **Telegram (long-polling)**, persistencia en **SQLite**, respaldos automáticos en **Git** para un vault de **Obsidian** y modo simulador realista para **Google Calendar** y **Google Sheets**.

La lógica de negocio, herramientas, agentes y base de datos están completamente desacoplados de Telegram (`src/factory.py` + `src/agents/orchestrator.py`), listos para exponer una API REST / Web App en la segunda iteración sin reescribir los agentes.

---

## Arquitectura del proyecto

```text
.
├── Dockerfile                  # python:3.11-slim + git configurado globalmente
├── docker-compose.yml          # Compatible con Docker Compose y Podman Compose (sin puertos)
├── requirements.txt
├── requirements-dev.txt
├── .env.example
├── credentials/                # Montado en :ro para credenciales de Google
├── data/                       # SQLite (/app/data/demo.db) y estado del simulador
├── vault_demo/                 # Vault de Obsidian montado en local (auto-inicializado + Git)
├── src/
│   ├── main.py                 # Entrypoint del contenedor
│   ├── config.py               # Configuración desde .env
│   ├── factory.py              # Composition root reutilizable por Telegram y futura API REST
│   ├── core/
│   │   ├── interfaces.py       # Protocolos agnósticos de proveedor LLM y herramientas
│   │   ├── database.py         # SQLite (mensajes, agent_runs, tool_calls, confirmaciones)
│   │   ├── llm_gemini.py       # SDK oficial google-genai con límites estrictos de coste
│   │   └── llm_mock.py         # Simulador LLM local ($0) para pruebas sin API key
│   ├── tools/
│   │   ├── obsidian.py         # Vault init + git commit pre-edición + 5 herramientas
│   │   ├── calendar_api.py     # Google Calendar + simulador + chequeo solapamientos + confirmación
│   │   ├── finance_api.py      # Google Sheets (readonly) + simulador realista de gastos
│   │   └── google_auth.py      # Carga de Service Account / OAuth token
│   ├── agents/
│   │   ├── base.py             # Runner acotado con auditoría en SQLite
│   │   ├── librarian.py        # Agente Bibliotecario (Obsidian)
│   │   ├── calendar_agent.py   # Agente Calendario
│   │   ├── finance_agent.py    # Agente Finanzas (solo lectura)
│   │   └── orchestrator.py     # Agente Orquestador desacoplado
│   └── interfaces/
│       └── telegram_bot.py     # Bot Telegram long-polling restringido a TELEGRAM_ALLOWED_USER_ID
└── tests/                      # Suite de pruebas unitarias y de integración
```

---

## Nota importante sobre Modelos IA y Costes

* **Por qué usa `GEMINI_API_KEY` dentro del contenedor:** Los modelos del entorno de escritorio de T3 Code / Antigravity (`gemini-4-hydrogen`, etc.) pertenecen a la sesión local del IDE y no exponen un endpoint externo que un contenedor Docker/Podman aislado pueda consumir sin clave. Por eso el contenedor utiliza el SDK oficial `google-genai` con `GEMINI_API_KEY` de **Google AI Studio**.
* **Modelo más barato configurado por defecto:** `gemini-3.1-flash-lite` (el modelo activo más económico de la familia Flash-Lite — ~$0.25 / 1M tokens de entrada y $1.50 / 1M de salida, con **tier gratuito** en Google AI Studio). *(Nota: `gemini-2.5-flash-lite` fue retirado para claves nuevas de AI Studio; también puedes usar `gemini-3.5-flash-lite` si lo prefieres).*
* **Protecciones anti-sobrecoste integradas:**
  * `MAX_OUTPUT_TOKENS=1024`
  * `MAX_HISTORY_MESSAGES=12`
  * `MAX_TOOL_ITERATIONS=6`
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
3. Comparte tu calendario y tu hoja de gastos con el email de la Service Account (en la hoja de gastos basta permiso de **Lector**; el código fuerza el scope `spreadsheets.readonly`).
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
