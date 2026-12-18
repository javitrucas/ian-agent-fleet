"""Application composition root (channel-agnostic for Telegram and future Web API)."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from src.agents.browser_agent import build_browser_agent
from src.agents.engineer import build_engineer_agent
from src.agents.graphic_agent import build_graphics_agent
from src.agents.memory_agent import build_memoria_toolkit, build_memory_agent
from src.agents.orchestrator import OrchestratorService
from src.agents.toolkits.agenda import build_agenda_toolkit
from src.agents.toolkits.entreno import build_entreno_toolkit
from src.agents.toolkits.finanzas import build_finanzas_toolkit
from src.agents.toolkits.musica import build_musica_toolkit
from src.agents.toolkits.notas import build_notas_toolkit
from src.tools.data_analysis import DataAnalysisService
from src.config import Settings
from src.core import job_executor, tool_policy
from src.core.action_log import ActionLog, UndoService
from src.core.agy_bridge_client import AgyQuotaGate
from src.core.attention import AttentionPolicy
from src.core.commitments import CommitmentService
from src.core.mcp_client import McpManager
from src.core.skills import SkillStore
from src.core.standing_grants import StandingGrants
from src.core.agent_catalog import resolve_model_alias
from src.core.autonomy import FleetAutonomyEngine
from src.core.background_jobs import LiveAgentTracker
from src.core.push import PushService
from src.core.budget import BudgetGuard
from src.core import user_location
from src.core.context_snapshot import ContextSnapshotService
from src.core.database import Database
from src.core.engineering_tasks import EngineeringTaskService
from src.core.expenses_autofill import ExpenseAutofillService
from src.core.location_prompts import TravelArrivalPrompt
from src.core.system_automations import install_system_automations
from src.core.interfaces import LLMClient
from src.core.langfuse_export import LangfuseExporter
from src.core.llm_gemini import GoogleGenAIClient
from src.core.llm_mock import MockLLMClient
from src.core.llm_router import ResilientLLMRouter
from src.core.media_staging import MediaStagingService
from src.core.memory import PreferenceMemoryStore
from src.core.transactive import TransactiveDirectory
from src.core.notifications import ReminderNotificationService
from src.core.schedules import ScheduleService, make_orchestrator_runner, migrate_morning_briefing, seed_weekly_review
from src.core.tts import EdgeTTSProvider, MockTTSProvider, TTSProvider
from src.core.vault_gardening import VaultGardenerService
from src.tools.browser import BrowserService
from src.tools.calendar_api import CalendarService
from src.tools.engineer import RepoEngineerService
from src.tools.finance_api import FinanceService
from src.tools.garmin_api import GarminService
from src.tools.gmail_api import GmailService
from src.tools.graphics import GraphicsService
from src.tools.maps_api import MapsService
from src.tools.obsidian import ObsidianVaultService
from src.tools.spotify_api import SpotifyService
from src.tools.strava_api import StravaService
from src.tools.weather_api import WeatherService
from src.tools.web_search import WebSearchService


@dataclass
class AppContainer:
    """Holds initialized runtime services for the agent fleet."""

    settings: Settings
    db: Database
    vault_service: ObsidianVaultService
    memory_store: PreferenceMemoryStore
    calendar_service: CalendarService
    finance_service: FinanceService
    engineer_service: RepoEngineerService
    graphics_service: GraphicsService
    reminder_service: ReminderNotificationService
    orchestrator: OrchestratorService
    tts_provider: TTSProvider
    spotify_service: SpotifyService | None = None
    strava_service: StravaService | None = None
    weather_service: WeatherService | None = None
    web_search_service: WebSearchService | None = None
    maps_service: MapsService | None = None
    gmail_service: GmailService | None = None
    garmin_service: GarminService | None = None
    autonomy_engine: FleetAutonomyEngine | None = None
    context_snapshot: ContextSnapshotService | None = None
    media_staging: MediaStagingService | None = None
    gardener_service: VaultGardenerService | None = None
    schedule_service: ScheduleService | None = None
    engineering_service: EngineeringTaskService | None = None
    browser_service: BrowserService | None = None
    data_analysis_service: DataAnalysisService | None = None
    schedule_loop_owner: str = ""
    # Background jobs that were still running when the previous process stopped.
    interrupted_jobs: list[dict[str, Any]] = field(default_factory=list)
    budget_guard: BudgetGuard | None = None
    push_service: PushService | None = None
    expenses_autofill: ExpenseAutofillService | None = None
    arrival_prompt: TravelArrivalPrompt | None = None
    # «Quién sabe qué» (only with MEMORY_MODE=transactiva).
    transactive_directory: TransactiveDirectory | None = None
    # Agentic OS layer (docs/plan-agentic-os.md)
    attention: AttentionPolicy | None = None
    commitments: CommitmentService | None = None
    skills: SkillStore | None = None
    mcp_manager: McpManager | None = None
    action_log: ActionLog | None = None
    undo_service: UndoService | None = None
    standing_grants: StandingGrants | None = None


def build_llm_client(settings: Settings, db: Database | None = None) -> LLMClient:
    """Instantiate the configured LLM router (Gemini + Groq/OpenRouter fallback, or Mock)."""
    if settings.use_mock_llm:
        return MockLLMClient()
    saved = db.get_runtime_settings() if db is not None else {}
    groq_key = str(saved.get("groq_api_key") or settings.groq_api_key or "").strip()
    or_key = str(saved.get("openrouter_api_key") or settings.openrouter_api_key or "").strip()
    gem_client = GoogleGenAIClient(api_key=settings.gemini_api_key) if settings.gemini_api_key else None
    return ResilientLLMRouter(
        gemini_client=gem_client,
        groq_api_key=groq_key,
        openrouter_api_key=or_key,
        agy_quota=AgyQuotaGate(settings.agy_bridge_url, settings.agy_bridge_token),
    )


def build_tts_provider(settings: Settings) -> TTSProvider:
    """Instantiate the configured TTS provider (Edge TTS or Mock)."""
    if settings.use_mock_llm:
        return MockTTSProvider(max_chars=settings.tts_max_chars)
    return EdgeTTSProvider(voice=settings.tts_voice, max_chars=settings.tts_max_chars)


def build_app_container(settings: Settings) -> AppContainer:
    """Initialize DB, Obsidian vault (with Git init), tools, specialists, and orchestrator."""
    db = Database(settings.db_path)
    # Policy plane: tools built from here on are wrapped by guard_tools(), which reads these services
    # from the database object (so two containers in one process never share state).
    db.action_log = ActionLog(db)  # type: ignore[attr-defined]
    db.standing_grants = StandingGrants(db)  # type: ignore[attr-defined]
    job_executor.configure_limits(
        max_background_jobs=settings.max_background_jobs,
        max_parallel_subagents=settings.max_parallel_subagents,
    )
    attention = AttentionPolicy(db, settings=settings)
    commitments = CommitmentService(db, attention=attention, timezone_name=settings.timezone)
    push_service = PushService(db, settings.db_path.parent)
    db.add_notification_listener(push_service.notify_async)

    llm_client = build_llm_client(settings, db=db)
    budget_guard = BudgetGuard(db, daily_budget_usd=settings.daily_budget_usd, timezone_name=settings.timezone)
    if hasattr(llm_client, "budget_exceeded_fn"):
        llm_client.budget_exceeded_fn = budget_guard.is_exceeded
    media_staging = MediaStagingService(settings.db_path.parent / "media_staging")

    vault_service = ObsidianVaultService(
        vault_path=settings.vault_path,
        git_user_name=settings.git_user_name,
        git_user_email=settings.git_user_email,
        agent_git_name=settings.vault_agent_git_name,
        agent_git_email=settings.vault_agent_git_email,
        auto_link_min_similarity=settings.vault_autolink_min_similarity,
        db=db,
        embed_fn=getattr(llm_client, "embed_text", None),
        media_staging=media_staging,
    )
    vault_service.initialize_vault()
    memory_store = PreferenceMemoryStore(
        db=db,
        vault_service=vault_service,
        embed_fn=getattr(llm_client, "embed_text", None),
        mode=settings.memory_mode,
        hybrid_search=settings.memory_hybrid_search,
        contradictions=settings.memory_contradictions,
    )
    directory = (
        None
        if memory_store.legacy
        else TransactiveDirectory(db=db, vault_service=vault_service, memory_store=memory_store, mode=memory_store.mode)
    )
    memory_store.directory = directory

    calendar_service = CalendarService(
        use_mock=settings.use_mock_google,
        db=db,
        data_dir=settings.db_path.parent,
        credentials_path=settings.google_credentials_path,
        token_path=settings.google_token_path,
        calendar_id=settings.google_calendar_id,
        extra_calendars=settings.google_extra_calendars,
        timezone_name=settings.timezone,
    )

    finance_service = FinanceService(
        use_mock=settings.use_mock_google,
        sheet_id=settings.expenses_sheet_id,
        sheet_range=settings.expenses_sheet_range,
        credentials_path=settings.google_credentials_path,
        token_path=settings.google_token_path,
        timezone_name=settings.timezone,
        llm_client=None if settings.use_mock_llm else llm_client,
    )
    expenses_autofill = ExpenseAutofillService(
        db,
        finance_service,
        timezone_name=settings.timezone,
        check_time=settings.expenses_check_time,
    )
    engineering_service = EngineeringTaskService(db, settings, llm_client)
    engineer_service = RepoEngineerService(
        repo_path=settings.repo_path,
        db=db,
        settings=settings,
        vault_service=vault_service,
        llm_client=llm_client,
        task_service=engineering_service,
    )
    browser_service = (
        BrowserService(settings, settings.db_path.parent, db=db) if settings.browser_enabled else None
    )
    schedule_service = ScheduleService(db, settings.timezone)
    graphics_service = GraphicsService()
    data_analysis_service = DataAnalysisService(db, settings.db_path.parent)
    finance_service.data_analysis_service = data_analysis_service  # gastos → datasets de Natalia
    spotify_service = SpotifyService(
        use_mock=settings.use_mock_spotify,
        client_id=settings.spotify_client_id,
        client_secret=settings.spotify_client_secret,
        redirect_uri=settings.spotify_redirect_uri,
        token_path=settings.spotify_token_path,
    )
    strava_service = StravaService(
        use_mock=settings.use_mock_strava,
        client_id=settings.strava_client_id,
        client_secret=settings.strava_client_secret,
        redirect_uri=settings.strava_redirect_uri,
        token_path=settings.strava_token_path,
    )
    weather_service = WeatherService(
        use_mock=bool(settings.use_mock_llm or settings.use_mock_weather),
        default_timezone=settings.timezone,
    )
    web_search_service = WebSearchService(
        use_mock=bool(settings.use_mock_llm or settings.use_mock_web_search),
    )
    maps_service = MapsService(
        use_mock=bool(settings.use_mock_llm or settings.use_mock_maps),
    )
    gmail_service = GmailService(
        use_mock=settings.use_mock_google,
        db=db,
        oauth_client_path=settings.google_oauth_client_path,
        token_path=settings.google_token_path,
    )
    garmin_service = GarminService(
        use_mock=bool(settings.use_mock_llm or settings.use_mock_garmin),
        token_path=settings.garmin_token_path,
        timezone_name=settings.timezone,
    )
    reminder_service = ReminderNotificationService(
        db=db,
        vault_service=vault_service,
        calendar_service=calendar_service,
        timezone_name=settings.timezone,
    )
    gardener_service = VaultGardenerService(
        db=db,
        vault_service=vault_service,
        memory_store=memory_store,
        calendar_service=calendar_service,
        finance_service=finance_service,
        garmin_service=garmin_service,
        strava_service=strava_service,
        timezone_name=settings.timezone,
    )

    toolkits = [
        build_agenda_toolkit(
            calendar_service=calendar_service,
            memory_store=memory_store,
            weather_service=weather_service,
            maps_service=maps_service,
            gmail_service=gmail_service,
        ),
        build_notas_toolkit(
            vault_service=vault_service,
            memory_store=memory_store,
            reminder_service=reminder_service,
            gardener_service=gardener_service,
            directory=directory,
        ),
        build_finanzas_toolkit(finance_service=finance_service, memory_store=memory_store),
        build_memoria_toolkit(memory_store=memory_store, directory=directory),
        build_musica_toolkit(spotify_service=spotify_service, memory_store=memory_store),
        build_entreno_toolkit(
            strava_service=strava_service,
            memory_store=memory_store,
            weather_service=weather_service,
            vault_service=vault_service,
            garmin_service=garmin_service,
        ),
    ]
    # External MCP servers become extra packages (none unless data/mcp_servers.json lists some).
    mcp_manager = McpManager.from_settings(settings, db)
    tool_policy.set_mcp_classifier(mcp_manager)
    toolkits.extend(mcp_manager.toolkits())
    skills = (
        SkillStore(settings.vault_path / "_ian" / "Skills", vault_root=settings.vault_path)
        if settings.skills_enabled
        else None
    )
    memory_agent = build_memory_agent(
        memory_store=memory_store, llm_client=llm_client, db=db, settings=settings, directory=directory
    )
    engineer_agent = build_engineer_agent(
        engineer_service=engineer_service,
        llm_client=llm_client,
        db=db,
        settings=settings,
        memory_store=memory_store,
        web_search_service=web_search_service,
        task_service=engineering_service,
    )
    graphics_agent = build_graphics_agent(
        graphics_service=graphics_service,
        data_analysis_service=data_analysis_service,
        llm_client=llm_client,
        db=db,
        settings=settings,
        memory_store=memory_store,
        maps_service=maps_service,
    )
    browser_agent = (
        build_browser_agent(
            browser_service,
            llm_client,
            db,
            settings,
            memory_store=memory_store,
            web_search_service=web_search_service,
            maps_service=maps_service,
        )
        if browser_service is not None
        else None
    )

    user_location.configure(db, weather_service=weather_service, maps_service=maps_service)

    context_snapshot = ContextSnapshotService(
        cache_path=settings.db_path.parent / "context_snapshot.json",
        timezone_name=settings.timezone,
        db=db,
        weather_service=weather_service,
        calendar_service=calendar_service,
        garmin_service=garmin_service,
        strava_service=strava_service,
        finance_service=finance_service,
    )
    if settings.use_mock_llm:
        context_snapshot.refresh(force=False)
    elif not context_snapshot.get_snapshot():
        threading.Thread(target=context_snapshot.refresh, daemon=True, name="context-snapshot-init").start()

    orchestrator = OrchestratorService(
        llm_client=llm_client,
        db=db,
        settings=settings,
        calendar_service=calendar_service,
        toolkits=toolkits,
        memory_agent=memory_agent,
        memory_store=memory_store,
        engineer_agent=engineer_agent,
        graphics_agent=graphics_agent,
        browser_agent=browser_agent,
        schedule_service=schedule_service,
        web_search_service=web_search_service,
        context_snapshot=context_snapshot,
        media_staging=media_staging,
        live_tracker=LiveAgentTracker(db=db),
        commitments=commitments,
        skills=skills,
    )
    mcp_manager.start(background=True)
    orchestrator.trace_exporter = LangfuseExporter.from_settings(settings)
    if directory is not None:
        # Pointers are checked against the fleet that really started (broken ones are never routed to).
        directory.validate(
            available_toolkits=set(orchestrator.toolkits),
            available_tools={f"delegate_to_{name}" for name in orchestrator.specialists},
        )
        gardener_service.directory = directory
    interrupted_jobs = orchestrator.live_tracker.recover_interrupted_jobs()
    if interrupted_jobs:
        db.create_notification(
            title="Tareas interrumpidas por un reinicio",
            body=format_interrupted_jobs(interrupted_jobs)[:1200],
            kind="system",
            source_agent="orchestrator",
        )

    tts_provider = build_tts_provider(settings)

    schedule_service.set_runner(make_orchestrator_runner(orchestrator, settings.timezone))
    migrate_morning_briefing(db, schedule_service)
    schedule_service.migrate_retired_agents()
    seed_weekly_review(db, schedule_service)
    engineering_service.live_tracker = orchestrator.live_tracker
    engineering_service.notify_fn = _make_engineering_notifier(db, schedule_service)

    # Apply persisted runtime overrides from SQLite if present (enforcing Gemini-only models)
    saved = db.get_runtime_settings()
    if isinstance(saved.get("orchestrator_model"), str) and saved["orchestrator_model"].strip():
        orchestrator.orchestrator_model = resolve_model_alias(saved["orchestrator_model"].strip())
    if isinstance(saved.get("max_history_messages"), int) and saved["max_history_messages"] >= 2:
        orchestrator.max_history_messages = int(saved["max_history_messages"])
    if isinstance(saved.get("max_tool_iterations"), int) and saved["max_tool_iterations"] >= 4:
        orchestrator.max_tool_iterations = max(4, min(60, int(saved["max_tool_iterations"])))
    if isinstance(saved.get("agent_models"), dict):
        for agent_key, model_val in saved["agent_models"].items():
            if isinstance(model_val, str) and model_val.strip():
                clean_m = resolve_model_alias(model_val.strip())
                if agent_key == "orchestrator":
                    orchestrator.orchestrator_model = clean_m
                elif agent_key in orchestrator.specialists:
                    orchestrator.specialists[agent_key].model_name = clean_m
    if isinstance(saved.get("tts_max_chars"), int) and saved["tts_max_chars"] >= 100:
        if hasattr(tts_provider, "max_chars"):
            setattr(tts_provider, "max_chars", int(saved["tts_max_chars"]))

    autonomy_engine = FleetAutonomyEngine(
        db=db,
        garmin_service=garmin_service,
        spotify_service=spotify_service,
        weather_service=weather_service,
        maps_service=maps_service,
        calendar_service=calendar_service,
        vault_service=vault_service,
        gmail_service=gmail_service,
        context_snapshot=context_snapshot,
        gardener_service=gardener_service,
        llm_fn=make_autonomy_llm_fn(llm_client, settings),
        sleep_cycle_hour=settings.sleep_cycle_hour,
        sleep_cycle_minute=settings.sleep_cycle_minute,
        vault_gardening_weekday=settings.vault_gardening_weekday,
        timezone_name=settings.timezone,
    )

    _register_location_listeners(schedule_service, context_snapshot)

    # Attention plane: every proactive emitter goes through one policy (quiet hours, urgency, digest).
    reminder_service.set_attention(attention)
    reminder_service.set_commitments(commitments)
    autonomy_engine.set_attention(attention)
    schedule_service.set_attention(attention)
    schedule_service.set_gate_providers(
        calendar_events_today=lambda: _count_events_today(calendar_service, settings.timezone),
        open_commitments=lambda: len(commitments.list_open(limit=50)),
    )
    expenses_autofill.set_attention(attention)
    gardener_service.set_attention(attention)
    undo_service = UndoService(
        db.action_log,  # type: ignore[attr-defined]
        calendar=calendar_service, reminders=reminder_service, finance=finance_service,
        vault=vault_service, db=db,
    )
    db.undo_service = undo_service  # type: ignore[attr-defined]  # Telegram /deshacer reads it from here
    db.attention = attention  # type: ignore[attr-defined]

    arrival_prompt = TravelArrivalPrompt(db, calendar_service)
    arrival_prompt.set_attention(attention)
    container = AppContainer(
        settings=settings,
        db=db,
        vault_service=vault_service,
        memory_store=memory_store,
        calendar_service=calendar_service,
        finance_service=finance_service,
        engineer_service=engineer_service,
        graphics_service=graphics_service,
        reminder_service=reminder_service,
        orchestrator=orchestrator,
        tts_provider=tts_provider,
        spotify_service=spotify_service,
        strava_service=strava_service,
        weather_service=weather_service,
        web_search_service=web_search_service,
        maps_service=maps_service,
        gmail_service=gmail_service,
        garmin_service=garmin_service,
        autonomy_engine=autonomy_engine,
        context_snapshot=context_snapshot,
        media_staging=media_staging,
        gardener_service=gardener_service,
        schedule_service=schedule_service,
        transactive_directory=directory,
        engineering_service=engineering_service,
        browser_service=browser_service,
        data_analysis_service=data_analysis_service,
        interrupted_jobs=interrupted_jobs,
        budget_guard=budget_guard,
        push_service=push_service,
        expenses_autofill=expenses_autofill,
        arrival_prompt=arrival_prompt,
        attention=attention,
        commitments=commitments,
        skills=skills,
        mcp_manager=mcp_manager,
        action_log=db.action_log,  # type: ignore[attr-defined]
        undo_service=undo_service,
        standing_grants=db.standing_grants,  # type: ignore[attr-defined]
    )
    # Built-in automations become editable schedules (Tareas programadas); the loops stop running them.
    if install_system_automations(container) and autonomy_engine is not None:
        autonomy_engine.scheduled_externally = True
    return container


def _count_events_today(calendar_service: Any, timezone_name: str) -> int:
    """Events left today, for the schedule gate «calendario_hoy» (fails open: errors mean «run»)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo(timezone_name))
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    res = calendar_service.list_events(start.isoformat(), (start.replace(hour=23, minute=59)).isoformat())
    events = res.get("events") if isinstance(res, dict) else res
    return len(events or [])


def format_interrupted_jobs(jobs: list[dict[str, Any]]) -> str:
    """Human summary of background tasks lost to a restart, so the user can relaunch them."""
    lines = ["El servicio se reinició mientras estas tareas corrían en segundo plano. No se relanzan solas "
             "(pueden haber hecho parte del trabajo); pídemelas de nuevo si las necesitas:"]
    for job in jobs[:10]:
        lines.append(f"- {job.get('agent_name', '?')}: {str(job.get('task', ''))[:160]}")
    if len(jobs) > 10:
        lines.append(f"- … y {len(jobs) - 10} más")
    return "\n".join(lines)


def _register_location_listeners(schedule_service: ScheduleService | None, context_snapshot: Any) -> None:
    """When Javi says he is somewhere else, re-adjust what depended on the old place."""
    import threading

    def _schedules(new: dict[str, Any], old: dict[str, Any] | None) -> str:
        if schedule_service is None or (old and old.get("timezone") == new.get("timezone")):
            return ""
        moved = schedule_service.realign_to_timezone()
        return f"{moved} programación(es) movidas a la hora local" if moved else ""

    def _context(new: dict[str, Any], old: dict[str, Any] | None) -> str:
        if context_snapshot is None:
            return ""
        threading.Thread(
            target=lambda: context_snapshot.refresh(force=True), daemon=True, name="location-context-refresh"
        ).start()
        return f"tiempo y contexto de {new.get('city')}"

    user_location.add_change_listener(_schedules)
    user_location.add_change_listener(_context)


def _make_engineering_notifier(db: Database, schedule_service: ScheduleService):
    """Deliver Taller results to the web inbox and, when Telegram is running, to the chat."""
    import logging

    log = logging.getLogger(__name__)

    def _notify(title: str, body: str, task: dict) -> None:
        try:
            db.create_notification(title=title, body=body[:1200], kind="engineering", source_agent="engineer")
        except Exception:
            log.exception("No se pudo crear la notificación del Taller")
        send_fn = schedule_service.default_telegram_send_fn
        if send_fn is not None:
            # Same thread-safe path schedules use (async fn scheduled on the bot's loop).
            schedule_service._send_telegram(send_fn, f"{title}\n\n{body}"[:3900], schedule_service._loop)

    return _notify


def make_autonomy_llm_fn(llm_client: LLMClient, settings: Settings):
    """Cheap one-shot JSON call for the autonomy engine (email triage tiebreaker, travel extraction).

    Returns None in mock mode so the engine falls back to its zero-token rules.
    """
    if settings.use_mock_llm or llm_client is None:
        return None

    def _call(system_instruction: str, user_text: str, max_output_tokens: int = 600) -> str:
        chooser = getattr(llm_client, "choose_best_model", None)
        model = chooser("auto") if callable(chooser) else settings.gemini_model
        turn = llm_client.generate(
            model=model,
            system_instruction=system_instruction,
            messages=[llm_client.make_user_message(user_text)],
            tools=None,
            max_output_tokens=max_output_tokens,
            thinking_budget=0,
        )
        return turn.text or ""

    return _call
