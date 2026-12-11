"""Daily LLM spend guard: per-agent cost today, alerts at 80 % / 100 %, free-only mode when exceeded.

Costs are *estimates* from logged token usage (``agent_runs``) and the price table in
``agent_catalog.MODEL_PRICING_PER_1M_USD``. Free-tier calls are priced as if they were
paid, so the figure is an upper bound: good enough to stop a runaway loop or a
misconfigured paid model from burning money overnight.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, time as dtime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.core.agent_catalog import estimate_cost_usd
from src.core.database import Database

logger = logging.getLogger(__name__)

ALERT_THRESHOLDS: tuple[float, ...] = (0.8, 1.0)
_ALERTS_KEY = "budget_alerts_sent"


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


class BudgetGuard:
    """Computes today's estimated spend and decides when the fleet must fall back to $0 models."""

    def __init__(self, db: Database, *, daily_budget_usd: float, timezone_name: str, cache_ttl_sec: float = 30.0) -> None:
        self.db = db
        self.daily_budget_usd = max(0.0, float(daily_budget_usd or 0.0))
        self.timezone_name = timezone_name
        self._cache_ttl = cache_ttl_sec
        self._cache: tuple[float, dict[str, Any]] | None = None
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.daily_budget_usd > 0

    def _today_bounds_utc(self) -> tuple[str, str]:
        tz = _tz(self.timezone_name)
        local_today = datetime.now(tz).date()
        start = datetime.combine(local_today, dtime.min, tzinfo=tz).astimezone(timezone.utc)
        return start.isoformat(), local_today.isoformat()

    def spend_today(self, *, use_cache: bool = True) -> dict[str, Any]:
        """Return ``{"date", "total_usd", "budget_usd", "ratio", "per_agent": {agent: usd}}``."""
        now = time.monotonic()
        with self._lock:
            if use_cache and self._cache and now - self._cache[0] < self._cache_ttl:
                return self._cache[1]
        start_utc, local_date = self._today_bounds_utc()
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT agent_name, model_name, SUM(input_tokens) AS tin, SUM(output_tokens) AS tout "
                "FROM agent_runs WHERE created_at >= ? GROUP BY agent_name, model_name",
                (start_utc,),
            ).fetchall()
        per_agent: dict[str, float] = {}
        for row in rows:
            cost = estimate_cost_usd(str(row["model_name"]), int(row["tin"] or 0), int(row["tout"] or 0))
            per_agent[str(row["agent_name"])] = per_agent.get(str(row["agent_name"]), 0.0) + cost
        total = round(sum(per_agent.values()), 6)
        snapshot = {
            "date": local_date,
            "total_usd": total,
            "budget_usd": self.daily_budget_usd,
            "ratio": round(total / self.daily_budget_usd, 4) if self.enabled else 0.0,
            "per_agent": {k: round(v, 6) for k, v in sorted(per_agent.items(), key=lambda kv: -kv[1])},
            "free_only": self.enabled and total >= self.daily_budget_usd,
        }
        with self._lock:
            self._cache = (now, snapshot)
        return snapshot

    def is_exceeded(self) -> bool:
        """True when today's estimated spend reached the budget (router must use $0 models only)."""
        if not self.enabled:
            return False
        try:
            return bool(self.spend_today()["free_only"])
        except Exception:  # noqa: BLE001 - a broken guard must never block the fleet
            logger.exception("No se pudo calcular el gasto diario")
            return False

    def pending_alerts(self) -> list[str]:
        """Messages for thresholds crossed today that were not announced yet (marks them sent)."""
        if not self.enabled:
            return []
        snap = self.spend_today(use_cache=False)
        saved = self.db.get_runtime_settings().get(_ALERTS_KEY)
        sent = saved if isinstance(saved, dict) and saved.get("date") == snap["date"] else {"date": snap["date"], "levels": []}
        out: list[str] = []
        for level in ALERT_THRESHOLDS:
            key = f"{level:.2f}"
            if snap["ratio"] >= level and key not in sent["levels"]:
                sent["levels"].append(key)
                out.append(format_budget_alert(snap, level))
        if out:
            self.db.set_runtime_settings({_ALERTS_KEY: sent})
        return out


def format_budget_alert(snap: dict[str, Any], level: float) -> str:
    top = ", ".join(f"{agent} ${usd:.3f}" for agent, usd in list(snap["per_agent"].items())[:4]) or "—"
    if level >= 1.0:
        head = (
            f"💸 Presupuesto diario agotado: ${snap['total_usd']:.3f} de ${snap['budget_usd']:.2f}. "
            "Hasta mañana la flota usa solo modelos gratuitos."
        )
    else:
        head = f"💸 Llevas el {int(snap['ratio'] * 100)} % del presupuesto diario (${snap['total_usd']:.3f} de ${snap['budget_usd']:.2f})."
    return f"{head}\nPor agente: {top}"


def format_budget_report(snap: dict[str, Any]) -> str:
    lines = [f"💸 Gasto estimado hoy ({snap['date']}): ${snap['total_usd']:.4f}"]
    if snap["budget_usd"] > 0:
        lines.append(f"Presupuesto: ${snap['budget_usd']:.2f} ({int(snap['ratio'] * 100)} %)")
        if snap["free_only"]:
            lines.append("⚠️ Agotado: solo modelos gratuitos hasta mañana.")
    else:
        lines.append("Sin presupuesto diario (define DAILY_BUDGET_USD en .env para activarlo).")
    for agent, usd in snap["per_agent"].items():
        lines.append(f"• {agent}: ${usd:.4f}")
    lines.append("(Estimación por tokens; los modelos gratuitos se cuentan a precio de pago.)")
    return "\n".join(lines)
