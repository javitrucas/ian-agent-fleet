"""Centralized configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "si", "sí"}


def _as_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    return int(value.strip())


def _as_float(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    return float(value.strip().replace(",", "."))


def _resolve_container_or_local_path(raw: str, default_rel: str) -> Path:
    """Resolve `/app/...` container paths to local project paths when running natively on Windows."""
    cleaned = (raw or default_rel).strip()
    if os.name == "nt" and cleaned.startswith("/app/") and not Path("/app").exists():
        return Path.cwd() / cleaned.removeprefix("/app/")
    return Path(cleaned)


def _resolve_repo_path(raw: str) -> Path:
    """Resolve repository path inside container (`/app/repo` or `/app`) or local cwd."""
    if raw and raw.strip():
        return Path(raw.strip())
    if Path("/app/repo").exists():
        return Path("/app/repo")
    if Path("/app/src").exists() and os.name != "nt":
        return Path("/app")
    return Path.cwd()


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from `.env` and environment variables."""

    telegram_bot_token: str
    telegram_allowed_user_id: int

    gemini_api_key: str
    gemini_model: str
    orchestrator_model: str
    specialist_model: str

    max_output_tokens: int
    max_history_messages: int
    max_tool_iterations: int
    thinking_budget: int

    use_mock_google: bool
    use_mock_llm: bool

    google_credentials_path: Path
    google_token_path: Path
    google_calendar_id: str
    expenses_sheet_id: str
    expenses_sheet_range: str
    timezone: str

    vault_path: Path
    db_path: Path
    git_user_name: str
    git_user_email: str
    log_level: str
    google_extra_calendars: str = ""
    vault_agent_git_name: str = "Ian (agente)"
    vault_agent_git_email: str = "ian-agente@local"
    vault_autolink_min_similarity: float | None = None
    google_oauth_client_path: Path = Path("credentials/client_secret.json")
    tts_mode: str = "auto"
    tts_voice: str = "es-ES-AlvaroNeural"
    tts_max_chars: int = 600
    repo_path: Path = Path(".")
    web_enabled: bool = True
    # Proactive notices (reminders, schedules, Taller...) also go to Telegram. Off: web app push only.
    proactive_telegram: bool = False
    web_host: str = "0.0.0.0"
    web_port: int = 8000
    web_auth_token: str = ""
    web_allowed_hosts: str = ""
    engineer_model: str = ""
    engineer_api_key: str = ""
    engineer_use_vertex: bool = False
    agy_bridge_url: str = "http://host.docker.internal:8765"
    agy_bridge_token: str = ""
    use_mock_spotify: bool = True
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    spotify_redirect_uri: str = "http://localhost:8000/callback/spotify"
    spotify_token_path: Path = Path("data/spotify_token.json")
    use_mock_strava: bool = True
    strava_client_id: str = ""
    strava_client_secret: str = ""
    strava_redirect_uri: str = "http://localhost:8000/callback/strava"
    strava_token_path: Path = Path("data/strava_token.json")
    use_mock_garmin: bool = True
    garmin_token_path: Path = Path("data/garmin_tokens")
    groq_api_key: str = ""
    openrouter_api_key: str = ""
    use_mock_weather: bool = False
    use_mock_web_search: bool = False
    use_mock_maps: bool = False
    sleep_cycle_hour: int = 3
    sleep_cycle_minute: int = 0
    vault_gardening_weekday: int = 6
    # "legacy" (default) or "transactiva": personal notes + agentic memory + «quién sabe qué».
    memory_mode: str = "legacy"
    # Name of the vault in Javi's Obsidian app, for "Abrir en Obsidian" links (obsidian://open?vault=…).
    obsidian_vault_name: str = "ian-fleet-vault"
    # Engineer workshop (isolated worktrees, never the deploy checkout)
    github_token: str = ""
    github_repo: str = ""
    engineer_git_name: str = "Valencia (Ian)"
    engineer_git_email: str = "ian-ingeniera@local"
    engineer_max_steps: int = 40
    # Web browsing agent (headless Chromium on demand)
    browser_enabled: bool = True
    use_mock_browser: bool = False
    browser_idle_timeout_sec: int = 120
    # Pending approvals older than this expire instead of running out of context.
    confirmation_ttl_hours: int = 24
    # Local time of the daily "¿apunto los gastos de hoy?" check (HH:MM, "off" disables it).
    expenses_check_time: str = "21:30"
    # Daily LLM spend guard (USD, estimated from token usage). 0 disables it.
    daily_budget_usd: float = 0.0
    # Optional Langfuse export of turn traces (empty = disabled).
    langfuse_host: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    # --- Agentic OS layer (see docs/plan-agentic-os.md). Every default keeps the old behaviour safe. ---
    # Execution plane: bounded pool for background agents / schedules instead of one thread per job.
    max_background_jobs: int = 3
    max_parallel_subagents: int = 4
    # Attention plane: quiet hours ("HH:MM-HH:MM", "off" disables), digest times and push cap per day.
    quiet_hours: str = "23:00-07:30"
    digest_times: str = "09:00,18:00"
    max_push_per_day: int = 10
    # Capability plane: user-editable skills in the vault and external MCP servers (lazy, capped).
    skills_enabled: bool = True
    mcp_servers_file: str = "data/mcp_servers.json"
    mcp_max_active: int = 2
    mcp_idle_seconds: int = 300
    # Memory plane: BM25+embeddings fusion and semantic supersession of near-identical hints.
    memory_hybrid_search: bool = True
    memory_contradictions: bool = True

    @classmethod
    def from_env(cls, env_file: str | Path | None = None) -> "Settings":
        """Load settings from optional `.env` file and process environment."""
        if env_file is not None:
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            load_dotenv(override=False)

        default_model = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest").strip() or "gemini-flash-lite-latest"

        return cls(
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_allowed_user_id=_as_int(os.getenv("TELEGRAM_ALLOWED_USER_ID"), 0),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=default_model,
            orchestrator_model=os.getenv("ORCHESTRATOR_MODEL", default_model).strip() or default_model,
            specialist_model=os.getenv("SPECIALIST_MODEL", default_model).strip() or default_model,
            max_output_tokens=_as_int(os.getenv("MAX_OUTPUT_TOKENS"), 1024),
            max_history_messages=_as_int(os.getenv("MAX_HISTORY_MESSAGES"), 12),
            max_tool_iterations=_as_int(os.getenv("MAX_TOOL_ITERATIONS"), 24),
            thinking_budget=_as_int(os.getenv("THINKING_BUDGET"), 0),
            use_mock_google=_as_bool(os.getenv("USE_MOCK_GOOGLE"), True),
            use_mock_llm=_as_bool(os.getenv("USE_MOCK_LLM"), False),
            google_credentials_path=_resolve_container_or_local_path(
                os.getenv("GOOGLE_CREDENTIALS_PATH", "/app/credentials/service_account.json"),
                "credentials/service_account.json",
            ),
            google_token_path=_resolve_container_or_local_path(
                os.getenv("GOOGLE_TOKEN_PATH", "/app/data/google_token.json"),
                "data/google_token.json",
            ),
            google_oauth_client_path=_resolve_container_or_local_path(
                os.getenv("GOOGLE_OAUTH_CLIENT_PATH", "/app/credentials/client_secret.json"),
                "credentials/client_secret.json",
            ),
            google_calendar_id=os.getenv("GOOGLE_CALENDAR_ID", "primary").strip() or "primary",
            google_extra_calendars=os.getenv("GOOGLE_EXTRA_CALENDARS", "").strip(),
            expenses_sheet_id=os.getenv("EXPENSES_SHEET_ID", "").strip(),
            expenses_sheet_range=os.getenv("EXPENSES_SHEET_RANGE", "Gastos!A1:F200").strip() or "Gastos!A1:F200",
            timezone=os.getenv("TIMEZONE", "Europe/Madrid").strip() or "Europe/Madrid",
            vault_path=_resolve_container_or_local_path(
                os.getenv("VAULT_PATH", "/app/vault_demo"),
                "vault_demo",
            ),
            db_path=_resolve_container_or_local_path(
                os.getenv("DB_PATH", "/app/data/demo.db"),
                "data/demo.db",
            ),
            git_user_name=os.getenv("GIT_USER_NAME", "Agente Obsidian").strip() or "Agente Obsidian",
            git_user_email=os.getenv("GIT_USER_EMAIL", "agente@local.demo").strip() or "agente@local.demo",
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
            vault_agent_git_name=os.getenv("VAULT_AGENT_GIT_NAME", "Ian (agente)").strip() or "Ian (agente)",
            vault_agent_git_email=os.getenv("VAULT_AGENT_GIT_EMAIL", "ian-agente@local").strip() or "ian-agente@local",
            vault_autolink_min_similarity=(
                float(os.getenv("VAULT_AUTOLINK_MIN_SIM", "")) if os.getenv("VAULT_AUTOLINK_MIN_SIM", "").strip() else None
            ),
            tts_mode=(os.getenv("TTS_MODE", "auto").strip().lower() or "auto"),
            tts_voice=os.getenv("TTS_VOICE", "es-ES-AlvaroNeural").strip() or "es-ES-AlvaroNeural",
            tts_max_chars=_as_int(os.getenv("TTS_MAX_CHARS"), 600),
            repo_path=_resolve_repo_path(os.getenv("REPO_PATH", "")),
            web_enabled=_as_bool(os.getenv("WEB_ENABLED"), True),
            proactive_telegram=_as_bool(os.getenv("PROACTIVE_TELEGRAM"), False),
            web_host=os.getenv("WEB_HOST", "0.0.0.0").strip() or "0.0.0.0",
            web_port=_as_int(os.getenv("WEB_PORT"), 8000),
            web_auth_token=os.getenv("WEB_AUTH_TOKEN", "").strip(),
            web_allowed_hosts=os.getenv("WEB_ALLOWED_HOSTS", "").strip(),
            engineer_model=os.getenv("ENGINEER_MODEL", "").strip(),
            engineer_api_key=os.getenv("ENGINEER_API_KEY", "").strip(),
            engineer_use_vertex=_as_bool(os.getenv("ENGINEER_USE_VERTEX"), False),
            agy_bridge_url=os.getenv("AGY_BRIDGE_URL", "http://host.docker.internal:8765").strip(),
            agy_bridge_token=os.getenv("AGY_BRIDGE_TOKEN", "").strip(),
            use_mock_spotify=_as_bool(os.getenv("USE_MOCK_SPOTIFY"), True),
            spotify_client_id=os.getenv("SPOTIFY_CLIENT_ID", "").strip(),
            spotify_client_secret=os.getenv("SPOTIFY_CLIENT_SECRET", "").strip(),
            spotify_redirect_uri=(
                os.getenv("SPOTIFY_REDIRECT_URI", "http://localhost:8000/callback/spotify").strip()
                or "http://localhost:8000/callback/spotify"
            ),
            spotify_token_path=_resolve_container_or_local_path(
                os.getenv("SPOTIFY_TOKEN_PATH", "/app/data/spotify_token.json"),
                "data/spotify_token.json",
            ),
            use_mock_strava=_as_bool(os.getenv("USE_MOCK_STRAVA"), True),
            strava_client_id=os.getenv("STRAVA_CLIENT_ID", "").strip(),
            strava_client_secret=os.getenv("STRAVA_CLIENT_SECRET", "").strip(),
            strava_redirect_uri=(
                os.getenv("STRAVA_REDIRECT_URI", "http://localhost:8000/callback/strava").strip()
                or "http://localhost:8000/callback/strava"
            ),
            strava_token_path=_resolve_container_or_local_path(
                os.getenv("STRAVA_TOKEN_PATH", "/app/data/strava_token.json"),
                "data/strava_token.json",
            ),
            use_mock_garmin=_as_bool(os.getenv("USE_MOCK_GARMIN"), True),
            garmin_token_path=_resolve_container_or_local_path(
                os.getenv("GARMIN_TOKEN_PATH", "/app/data/garmin_tokens"),
                "data/garmin_tokens",
            ),
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            openrouter_api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
            use_mock_weather=_as_bool(os.getenv("USE_MOCK_WEATHER"), False),
            use_mock_web_search=_as_bool(os.getenv("USE_MOCK_WEB_SEARCH"), False),
            use_mock_maps=_as_bool(os.getenv("USE_MOCK_MAPS"), False),
            sleep_cycle_hour=max(0, min(23, _as_int(os.getenv("SLEEP_CYCLE_HOUR"), 3))),
            memory_mode=(os.getenv("MEMORY_MODE", "legacy").strip().lower() or "legacy"),
            obsidian_vault_name=(os.getenv("OBSIDIAN_VAULT_NAME", "ian-fleet-vault").strip() or "ian-fleet-vault"),
            sleep_cycle_minute=max(0, min(59, _as_int(os.getenv("SLEEP_CYCLE_MINUTE"), 0))),
            vault_gardening_weekday=max(0, min(6, _as_int(os.getenv("VAULT_GARDENING_WEEKDAY"), 6))),
            github_token=os.getenv("GITHUB_TOKEN", "").strip(),
            github_repo=os.getenv("GITHUB_REPO", "").strip(),
            engineer_git_name=os.getenv("ENGINEER_GIT_NAME", "Valencia (Ian)").strip() or "Valencia (Ian)",
            engineer_git_email=os.getenv("ENGINEER_GIT_EMAIL", "ian-ingeniera@local").strip() or "ian-ingeniera@local",
            engineer_max_steps=max(8, min(120, _as_int(os.getenv("ENGINEER_MAX_STEPS"), 40))),
            browser_enabled=_as_bool(os.getenv("BROWSER_ENABLED"), True),
            use_mock_browser=_as_bool(os.getenv("USE_MOCK_BROWSER"), False),
            browser_idle_timeout_sec=max(30, min(900, _as_int(os.getenv("BROWSER_IDLE_TIMEOUT_SEC"), 120))),
            confirmation_ttl_hours=max(1, min(24 * 14, _as_int(os.getenv("CONFIRMATION_TTL_HOURS"), 24))),
            expenses_check_time=os.getenv("EXPENSES_CHECK_TIME", "21:30").strip() or "21:30",
            daily_budget_usd=max(0.0, _as_float(os.getenv("DAILY_BUDGET_USD"), 0.0)),
            langfuse_host=(os.getenv("LANGFUSE_HOST", "").strip().rstrip("/")),
            langfuse_public_key=os.getenv("LANGFUSE_PUBLIC_KEY", "").strip(),
            langfuse_secret_key=os.getenv("LANGFUSE_SECRET_KEY", "").strip(),
            max_background_jobs=max(1, min(8, _as_int(os.getenv("MAX_BACKGROUND_JOBS"), 3))),
            max_parallel_subagents=max(1, min(8, _as_int(os.getenv("MAX_PARALLEL_SUBAGENTS"), 4))),
            quiet_hours=os.getenv("QUIET_HOURS", "23:00-07:30").strip() or "23:00-07:30",
            digest_times=os.getenv("DIGEST_TIMES", "09:00,18:00").strip() or "09:00,18:00",
            max_push_per_day=max(1, min(100, _as_int(os.getenv("MAX_PUSH_PER_DAY"), 10))),
            skills_enabled=_as_bool(os.getenv("SKILLS_ENABLED"), True),
            mcp_servers_file=os.getenv("MCP_SERVERS_FILE", "data/mcp_servers.json").strip() or "data/mcp_servers.json",
            mcp_max_active=max(0, min(4, _as_int(os.getenv("MCP_MAX_ACTIVE"), 2))),
            mcp_idle_seconds=max(30, min(3600, _as_int(os.getenv("MCP_IDLE_SECONDS"), 300))),
            memory_hybrid_search=_as_bool(os.getenv("MEMORY_HYBRID_SEARCH"), True),
            memory_contradictions=_as_bool(os.getenv("MEMORY_CONTRADICTIONS"), True),
        )

    def validate_for_runtime(self) -> None:
        """Verify mandatory runtime credentials are configured."""
        if not self.telegram_bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN es obligatorio en .env.")
        if self.telegram_allowed_user_id <= 0:
            raise ValueError("TELEGRAM_ALLOWED_USER_ID debe ser un ID numérico válido de Telegram.")
        if not self.use_mock_llm and not any((self.gemini_api_key, self.groq_api_key, self.openrouter_api_key)):
            raise ValueError(
                "GEMINI_API_KEY es obligatorio cuando USE_MOCK_LLM=false. "
                "Para probar sin gastar tokens ni API key, activa USE_MOCK_LLM=true."
            )
        if not self.use_mock_google and not self.expenses_sheet_id:
            raise ValueError("EXPENSES_SHEET_ID es obligatorio cuando USE_MOCK_GOOGLE=false.")
