"""Ian's built-in automations as editable schedules (Tareas programadas).

Mail triage, travel from email, Garmin sync, rain alerts, the daily expenses check, the "¿Ya estás
en…?" prompt and the memory/notes maintenance used to be hardcoded loops. Now each one is a
schedule with ``action="system"``: Javi sees them in the app and can change when they run, pause
them, run them now and read their history. The loops stop running them once they are migrated.
"""

from __future__ import annotations

import logging
from typing import Any

from src.core.database import Database
from src.core.schedules import ScheduleError, ScheduleService

logger = logging.getLogger(__name__)

MIGRATION_KEY = "system_automations_migrated_v1"


def _summary(result: dict[str, Any] | None, *, done: str, nothing: str = "Nada nuevo.") -> dict[str, Any]:
    res = dict(result or {})
    status = str(res.get("status") or "ok")
    if status in {"disabled", "skipped"}:
        return {"status": "ok", "summary": "Servicio no conectado; no se ha hecho nada."}
    if status not in {"ok", "success", "already_completed"}:
        return {"status": "error", "error": str(res.get("message") or res.get("error") or status)}
    count = next(
        (int(res[k]) for k in ("notified_count", "synced_count", "alerts_count", "added_count", "count") if isinstance(res.get(k), int)),
        None,
    )
    if count is None:
        for key in ("notified", "created", "events", "alerts"):
            if isinstance(res.get(key), list):
                count = len(res[key])
                break
    if status == "already_completed":
        return {"status": "ok", "summary": "Ya estaba hecho hoy."}
    return {"status": "ok", "summary": done.format(n=count) if count else nothing}


def _definitions(container: Any) -> list[dict[str, Any]]:
    """Each automation: schedule defaults + the callable that does the work."""
    autonomy = getattr(container, "autonomy_engine", None)
    gardener = getattr(container, "gardener_service", None)
    expenses = getattr(container, "expenses_autofill", None)
    arrival = getattr(container, "arrival_prompt", None)
    cfg = container.db.get_autonomy_config()
    defs: list[dict[str, Any]] = []

    if autonomy is not None:
        defs += [
            {
                "task": "gmail_triage",
                "name": "Correos importantes",
                "prompt": "Revisa el correo nuevo y avísame solo de lo importante (sin promociones, redes sociales ni boletines).",
                "agent": "orchestrator",
                "kind": "interval", "every_minutes": 15,
                "enabled": bool(cfg.get("gmail_triage_alerts", True)),
                "run": lambda: _summary(autonomy.triage_important_emails(force=False), done="{n} aviso(s) de correo."),
            },
            {
                "task": "travel_email",
                "name": "Viajes del correo al calendario",
                "prompt": "Busca reservas de vuelos, trenes, buses y hoteles en el correo, las pasa al calendario y crea recordatorios de check-in y de salida.",
                "agent": "orchestrator",
                "kind": "interval", "every_minutes": 15,
                "enabled": bool(cfg.get("travel_from_email", True)),
                "run": lambda: _summary(autonomy.sync_travel_from_email(force=False), done="{n} viaje(s) procesado(s)."),
            },
            {
                "task": "garmin_sync",
                "name": "Entrenos de Garmin",
                "prompt": "Importa los entrenos nuevos de Garmin al calendario y a Obsidian (con tiempo y música).",
                "agent": "orchestrator",
                "kind": "interval", "every_minutes": max(5, int(cfg.get("garmin_poll_minutes", 20) or 20)),
                "enabled": bool(cfg.get("garmin_to_calendar", True) or cfg.get("garmin_to_obsidian", True)),
                "run": lambda: _summary(autonomy.sync_new_garmin_workouts(force=False), done="{n} entreno(s) nuevo(s)."),
            },
            {
                "task": "weather_check",
                "name": "Lluvia en entrenos al aire libre",
                "prompt": "Avisa si va a llover durante un entreno al aire libre de la agenda.",
                "agent": "orchestrator",
                "kind": "interval", "every_minutes": 60,
                "enabled": bool(cfg.get("outdoor_weather_alerts", True)),
                "run": lambda: _summary(
                    autonomy.check_outdoor_workout_weather_conflicts(force=False), done="{n} alerta(s) de lluvia."
                ),
            },
        ]
    if expenses is not None:
        at = expenses.check_time()

        def _expenses() -> dict[str, Any]:
            day = expenses.local_now().date().isoformat()
            res = expenses.daily_check(day)
            expenses.db.mark_external_event_processed(
                expenses._flag_key(day), "expenses", summary=str(res.get("outcome", "")), metadata=res
            )
            outcome = str(res.get("outcome") or "")
            return {"status": "ok", "summary": {
                "proposed": "Hay pagos sin apuntar: te he pedido confirmación.",
                "nudge": "No había nada apuntado hoy: te he preguntado.",
            }.get(outcome, "Todo apuntado.")}

        defs.append({
            "task": "expenses_check",
            "name": "Revisión de gastos del día",
            "prompt": "Compara los pagos de Apple Pay de hoy con la hoja de gastos y, si falta algo, te propone apuntarlo (o te pregunta si no hay nada).",
            "agent": "orchestrator",
            "kind": "daily", "time": at.strftime("%H:%M") if at else "21:30",
            "enabled": at is not None,
            "run": _expenses,
        })
    if arrival is not None:
        defs.append({
            "task": "travel_arrival",
            "name": "¿Ya estás en…? (tras un viaje)",
            "prompt": "Cuando un viaje del calendario llega a otra ciudad, te pregunta dónde estás para ajustar la hora local y el tiempo.",
            "agent": "orchestrator",
            "kind": "interval", "every_minutes": 10,
            "enabled": True,
            "run": lambda: {"status": "ok", "summary": (f"{n} pregunta(s) enviada(s)." if (n := len(arrival.check())) else "Nada nuevo.")},
        })
    if gardener is not None:
        defs += [
            {
                "task": "sleep_cycle",
                "name": "Ciclo de sueño de la memoria",
                "prompt": "Cada noche Ian repasa el día, consolida recuerdos y ordena la memoria.",
                "agent": "orchestrator",
                "kind": "daily",
                "time": f"{int(cfg.get('sleep_cycle_hour', 3)):02d}:{int(cfg.get('sleep_cycle_minute', 0)):02d}",
                "enabled": bool(cfg.get("sleep_cycle_enabled", True)),
                "run": lambda: _summary(gardener.run_sleep_cycle(force=False), done="Ciclo completado.", nothing="Ciclo completado."),
            },
            {
                "task": "vault_gardening",
                "name": "Jardinería semanal de notas",
                "prompt": "Una vez por semana Ian enlaza y ordena las notas de Obsidian.",
                "agent": "orchestrator",
                "kind": "weekly", "time": "04:00", "weekdays": [int(cfg.get("vault_gardening_weekday", 6))],
                "enabled": bool(cfg.get("vault_gardening_enabled", True)),
                "run": lambda: _summary(gardener.run_vault_gardening(force=False), done="Jardinería completada.", nothing="Jardinería completada."),
            },
        ]
    return defs


def install_system_automations(container: Any) -> list[str]:
    """Register the callables and, once, create a schedule per automation. Returns the task keys."""
    service: ScheduleService | None = getattr(container, "schedule_service", None)
    if service is None:
        return []
    defs = _definitions(container)
    for d in defs:
        service.register_system_task(d["task"], d["run"])
    db: Database = container.db
    if not db.get_runtime_settings().get(MIGRATION_KEY):
        existing = {str((s.get("params") or {}).get("task")) for s in service.list() if s.get("action") == "system"}
        for d in defs:
            if d["task"] in existing:
                continue
            data = {k: v for k, v in d.items() if k not in {"task", "run"}}
            data.update({"action": "system", "params": {"task": d["task"]}, "deliver_telegram": False, "deliver_web": False})
            try:
                service.create(data, created_by="system")
            except ScheduleError:
                logger.exception("No se pudo crear la automatización %s", d["task"])
        db.set_runtime_settings({MIGRATION_KEY: True})
    # The old switches stay ON underneath: the schedule (enabled / paused) is now what decides.
    switches = ("gmail_triage_alerts", "travel_from_email", "outdoor_weather_alerts", "sleep_cycle_enabled", "vault_gardening_enabled")
    current = db.get_autonomy_config()
    if any(not current.get(k) for k in switches):
        db.set_autonomy_config({k: True for k in switches})
    return [d["task"] for d in defs]
