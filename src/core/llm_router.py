"""Quota-aware multi-provider LLM router (Google AI Studio + Groq + OpenRouter) with live telemetry."""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from google.genai import types

from src.core.agy_bridge_client import AgyQuotaGate, is_agy_cli_model, normalize_agy_cli_model
from src.core.stt import TranscriptionError
from src.core.interfaces import LLMTurnResult, ToolCallRequest, ToolSpec
from src.core.llm_gemini import GoogleGenAIClient
from src.core.llm_openai_compat import OpenAICompatClient, ProviderHTTPError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelPoolSpec:
    """Declarative metadata for a model candidate in the resilience pool."""

    id: str
    provider: str  # "google" | "groq" | "openrouter"
    label: str
    tier: str  # "free" | "cheap" | "pro"
    quota_note: str
    supports_tools: bool = True
    cost_rank: int = 0  # 0 = $0 free, 1 = ultra-cheap
    intelligence_rank: int = 6  # higher = smarter reasoning/tool-use (1-10)
    latency_tier: str = "fast"  # "fast" | "medium" | "slow"


MODEL_POOL_SPECS: tuple[ModelPoolSpec, ...] = (
    # Tier 1: Fast Google AI Studio Free models with separate high/medium RPD buckets (<1.5s)
    ModelPoolSpec(
        "gemini-3.1-flash-lite",
        "google",
        "Gemini 3.1 Flash-Lite",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=7,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "gemini-3.1-flash-lite-preview",
        "google",
        "Gemini 3.1 Flash-Lite Preview",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=7,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "gemini-flash-lite-latest",
        "google",
        "Gemini Flash-Lite Latest",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=7,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "gemini-3.5-flash-lite",
        "google",
        "Gemini 3.5 Flash-Lite",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=7,
        latency_tier="fast",
    ),
    # Tier 2: External Free Tier Providers when keys are configured
    ModelPoolSpec(
        "groq/openai/gpt-oss-120b",
        "groq",
        "Groq · GPT-OSS 120B",
        "free",
        "Groq Free (cuota según cuenta)",
        cost_rank=0,
        intelligence_rank=8,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "groq/openai/gpt-oss-20b",
        "groq",
        "Groq · GPT-OSS 20B",
        "free",
        "Groq Free (cuota según cuenta)",
        cost_rank=0,
        intelligence_rank=8,
        latency_tier="fast",
    ),
    # Higher-capability Gemini Flash models. Actual quota is set by the project.
    ModelPoolSpec(
        "gemini-flash-latest",
        "google",
        "Gemini Flash Latest",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=9,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "gemini-3.8-flash",
        "google",
        "Gemini 3.8 Flash",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=10,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "gemini-3.7-flash",
        "google",
        "Gemini 3.7 Flash",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=8,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "gemini-3.6-flash",
        "google",
        "Gemini 3.6 Flash",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=8,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "gemini-3.5-flash",
        "google",
        "Gemini 3.5 Flash",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=8,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "gemini-3-flash-preview",
        "google",
        "Gemini 3 Flash Preview",
        "free",
        "AI Studio (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=8,
        latency_tier="fast",
    ),
    ModelPoolSpec(
        "groq/qwen/qwen3.8-27b",
        "groq",
        "Groq · Qwen 3.8 27B",
        "free",
        "Groq Free (cuota según cuenta)",
        intelligence_rank=8,
    ),
    # Tier 4: High-quota free Gemma 4 fallback (slower 8-14s due to built-in reasoning thoughts)
    ModelPoolSpec(
        "gemma-4-31b-it",
        "google",
        "Gemma 4 31B IT",
        "free",
        "AI Studio Gemma (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=7,
        latency_tier="slow",
    ),
    ModelPoolSpec(
        "gemma-4-26b-a4b-it",
        "google",
        "Gemma 4 26B A4B",
        "free",
        "AI Studio Gemma (cuota según proyecto)",
        cost_rank=0,
        intelligence_rank=6,
        latency_tier="slow",
    ),
    ModelPoolSpec(
        "openrouter/google/gemma-4-26b-a4b-it:free",
        "openrouter",
        "OpenRouter · Gemma 4 26B (:free)",
        "free",
        "OpenRouter Free (cuota compartida)",
        intelligence_rank=6,
        latency_tier="medium",
    ),
    ModelPoolSpec(
        "openrouter/google/gemma-4-31b-it:free",
        "openrouter",
        "OpenRouter · Gemma 4 31B (:free)",
        "free",
        "OpenRouter Free (cuota compartida)",
        intelligence_rank=7,
        latency_tier="medium",
    ),
    # Tier 5: Ultra-cheap paid OpenRouter fallback only if all $0 pools fail
    ModelPoolSpec(
        "openrouter/google/gemini-2.5-flash-lite",
        "openrouter",
        "OpenRouter · Gemini 2.5 Flash-Lite",
        "cheap",
        "OpenRouter (de pago, opt-in)",
        cost_rank=1,
        intelligence_rank=8,
        latency_tier="fast",
    ),
)

_POOL_BY_ID: dict[str, ModelPoolSpec] = {s.id: s for s in MODEL_POOL_SPECS}
AUTO_MODES = {"", "auto", "auto-free", "auto-cheap", "gratis", "barato", "free"}
AUTO_SMART_MODES = {"auto-smart", "smart", "inteligente", "best-free"}
_RETRY_DELAY_RE = re.compile(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+)")


@dataclass
class _ModelRuntimeState:
    status: str = "healthy"  # healthy | rpm_cooldown | overloaded_503 | daily_exhausted | retired_404
    cooldown_until: float = 0.0
    last_error: str = ""
    last_success_ts: float = 0.0
    last_latency_ms: int = 0
    day_key: str = field(default_factory=lambda: date.today().isoformat())
    calls_today: int = 0
    successes_today: int = 0
    errors_429_today: int = 0
    errors_503_today: int = 0
    consecutive_503: int = 0


# Documented Gemini marker for tool history imported from a model without signatures.
_IMPORTED_TOOL_SIGNATURE = b"skip_thought_signature_validator"


def _missing_gemini_tool_signature(exc: Exception) -> bool:
    message = str(exc).casefold()
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    return (
        (code == 400 or "400" in message or "invalid_argument" in message)
        and "thought_signature" in message and "missing" in message
    )


def _ensure_portable_to_gemini_messages(
    messages: list[Any], *, bridge_unsigned_native: bool = False,
) -> list[Any]:
    """Convert any dict/portable message history back to `types.Content` for Google GenAI."""
    converted: list[Any] = []
    for msg in messages:
        if isinstance(msg, types.Content):
            if bridge_unsigned_native and msg.role == "model":
                parts = list(msg.parts or [])
                first_call = next((i for i, part in enumerate(parts) if part.function_call), None)
                if first_call is not None and not parts[first_call].thought_signature:
                    parts[first_call] = parts[first_call].model_copy(update={"thought_signature": _IMPORTED_TOOL_SIGNATURE})
                    msg = msg.model_copy(update={"parts": parts})
            converted.append(msg)
            continue
        if isinstance(msg, dict) and "_gemini_calls" in msg:
            calls = msg["_gemini_calls"]
            parts: list[types.Part] = []
            for call, res in zip(calls["calls"], calls["results"], strict=True):
                parts.append(types.Part.from_function_response(name=call.name, response=res))
            converted.append(types.Content(role="user", parts=parts))
            continue
        if isinstance(msg, dict) and "_tool_result" in msg:
            tr = msg["_tool_result"]
            converted.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_function_response(name=tr["name"], response=tr["result"])],
                )
            )
            continue
        if isinstance(msg, dict):
            role = "model" if msg.get("role") in {"model", "assistant"} else "user"
            parts = []
            text_val = str(msg.get("content") or msg.get("text") or "").strip()
            if text_val:
                parts.append(types.Part.from_text(text=text_val))
            for index, tc in enumerate(msg.get("tool_calls") or []):
                fn = tc.get("function") or {}
                raw_args = fn.get("arguments") or "{}"
                try:
                    import json

                    args_obj = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    args_obj = {}
                part = types.Part.from_function_call(name=str(fn.get("name") or ""), args=args_obj)
                if index == 0:
                    part.thought_signature = _IMPORTED_TOOL_SIGNATURE
                parts.append(part)
            if not parts:
                parts.append(types.Part.from_text(text="."))
            converted.append(types.Content(role=role, parts=parts))
            continue
        converted.append(msg)
    return converted


class ResilientLLMRouter:
    """Multi-provider resilient router with live quota health tracking and zero-waste pre-selection."""

    def __init__(
        self,
        *,
        gemini_client: GoogleGenAIClient | None = None,
        groq_api_key: str = "",
        openrouter_api_key: str = "",
        agy_quota: AgyQuotaGate | None = None,
    ) -> None:
        self.gemini_client = gemini_client
        self.agy_quota = agy_quota
        self._lock = threading.Lock()
        self._states: dict[str, _ModelRuntimeState] = {}
        self.last_model_used: str = ""
        self.last_provider_used: str = ""
        self.groq_client: OpenAICompatClient | None = None
        self.openrouter_client: OpenAICompatClient | None = None
        # Set by the factory to BudgetGuard.is_exceeded: when True only $0 models are used.
        self.budget_exceeded_fn: Callable[[], bool] | None = None
        self.update_provider_keys(groq_api_key=groq_api_key, openrouter_api_key=openrouter_api_key)

    def update_provider_keys(
        self,
        *,
        groq_api_key: str | None = None,
        openrouter_api_key: str | None = None,
    ) -> None:
        with self._lock:
            if groq_api_key is not None:
                clean_groq = groq_api_key.strip()
                self.groq_client = (
                    OpenAICompatClient(
                        provider_name="groq",
                        api_key=clean_groq,
                        base_url="https://api.groq.com/openai/v1",
                        extra_headers={"User-Agent": "Ian-Agent-Fleet/1.0"},
                    )
                    if clean_groq
                    else None
                )
            if openrouter_api_key is not None:
                clean_or = openrouter_api_key.strip()
                self.openrouter_client = (
                    OpenAICompatClient(
                        provider_name="openrouter",
                        api_key=clean_or,
                        base_url="https://openrouter.ai/api/v1",
                        extra_headers={
                            "HTTP-Referer": "https://github.com/javitrucas/ian-agent-fleet",
                            "X-Title": "Ian Agent Fleet",
                        },
                    )
                    if clean_or
                    else None
                )

    def _provider_for_model(self, model_id: str) -> str:
        if model_id.startswith("groq/"):
            return "groq"
        if model_id.startswith("openrouter/"):
            return "openrouter"
        spec = _POOL_BY_ID.get(model_id)
        return spec.provider if spec else "google"

    def _is_provider_configured(self, provider: str) -> bool:
        if provider == "google":
            return self.gemini_client is not None
        if provider == "groq":
            return self.groq_client is not None
        if provider == "openrouter":
            return self.openrouter_client is not None
        return False

    def _get_state(self, model_id: str, now: float | None = None) -> _ModelRuntimeState:
        today = date.today().isoformat()
        st = self._states.get(model_id)
        if st is None:
            st = _ModelRuntimeState(day_key=today)
            self._states[model_id] = st
        elif st.day_key != today:
            # New day resets daily counters and daily_exhausted status automatically.
            st.day_key = today
            st.calls_today = 0
            st.successes_today = 0
            st.errors_429_today = 0
            st.errors_503_today = 0
        cur = now if now is not None else time.monotonic()
        if st.cooldown_until > 0 and cur >= st.cooldown_until and st.status != "retired_404":
            st.status = "healthy"
            st.cooldown_until = 0.0
        return st

    @staticmethod
    def _remaining_reset(headers: dict[str, str], resource: str) -> float:
        if headers.get(f"x-ratelimit-remaining-{resource}") != "0":
            return 0.0
        value = headers.get(f"x-ratelimit-reset-{resource}", "").strip()
        if not re.fullmatch(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h|d))+", value):
            return 0.0
        seconds = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}
        return sum(
            float(num) * seconds[unit]
            for num, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", value)
        )

    def _record_success(
        self, model_id: str, provider: str, latency_ms: int, rate_headers: dict[str, str] | None = None,
    ) -> None:
        with self._lock:
            now = time.monotonic()
            st = self._get_state(model_id, now)
            st.status = "healthy"
            st.cooldown_until = 0.0
            st.last_error = ""
            st.last_success_ts = time.time()
            st.last_latency_ms = latency_ms
            st.calls_today += 1
            st.successes_today += 1
            st.consecutive_503 = 0
            requests_reset = self._remaining_reset(rate_headers or {}, "requests")
            tokens_reset = self._remaining_reset(rate_headers or {}, "tokens")
            if max(requests_reset, tokens_reset) > 0:
                st.status = "daily_exhausted" if requests_reset >= tokens_reset else "rpm_cooldown"
                st.cooldown_until = now + max(requests_reset, tokens_reset)
            self.last_model_used = model_id
            self.last_provider_used = provider

    def _record_failure(self, model_id: str, exc: Exception) -> tuple[str, float]:
        err_str = str(exc)
        err_low = err_str.lower()
        retry_hint = getattr(exc, "retry_after_sec", None)
        status_code = getattr(exc, "status_code", None) or getattr(exc, "code", None)

        if status_code == 404 or "404" in err_str or "not_found" in err_low or "no longer available" in err_low:
            new_status = "retired_404"
            cooldown = 86400.0
        elif status_code == 429 or "429" in err_str or "resource_exhausted" in err_low or "rate limit" in err_low:
            m_delay = _RETRY_DELAY_RE.search(err_str)
            parsed_delay = float(m_delay.group(1)) if m_delay else None
            is_daily = (
                any(marker in err_low for marker in ("perday", "per day", "daily", "limit: 20", "free_tier_requests"))
                and "per minute" not in err_low
                and "tpm" not in err_low
                and "rpm" not in err_low
            ) or (parsed_delay is not None and parsed_delay >= 300.0)
            if is_daily:
                new_status = "daily_exhausted"
                cooldown = max(1.0, float(retry_hint or parsed_delay or 3600.0))
            else:
                new_status = "rpm_cooldown"
                raw_wait = retry_hint if retry_hint is not None else parsed_delay
                cooldown = float(raw_wait) if raw_wait and 1.0 <= float(raw_wait) <= 120.0 else 60.0
        elif (
            status_code in {500, 502, 503, 504}
            or any(code in err_str for code in ("500", "502", "503", "504"))
            or any(
                kw in err_low
                for kw in ("unavailable", "deadline_exceeded", "timeout", "timed out", "overloaded", "bad gateway")
            )
        ):
            new_status = "overloaded_503"
            cooldown = 20.0
        else:
            return "fatal", 0.0

        with self._lock:
            now = time.monotonic()
            st = self._get_state(model_id, now)
            if new_status == "overloaded_503":
                st.consecutive_503 += 1
                cooldown = min(120.0, 20.0 * (2 ** (st.consecutive_503 - 1)))
            else:
                st.consecutive_503 = 0
            st.status = new_status
            st.cooldown_until = now + cooldown
            st.last_error = err_str[:220]
            st.calls_today += 1
            if new_status in {"rpm_cooldown", "daily_exhausted"}:
                st.errors_429_today += 1
            elif new_status == "overloaded_503":
                st.errors_503_today += 1
        logger.warning("Router marcó %s como %s (cooldown %.0fs).", model_id, new_status, cooldown)
        return new_status, cooldown

    def _ordered_candidates(self, requested_model: str, *, include_paid: bool = True) -> list[str]:
        req_clean = (requested_model or "auto").strip()
        req_low = req_clean.lower()
        is_smart = req_low in AUTO_SMART_MODES
        is_auto = req_low in AUTO_MODES or is_smart

        specs = [spec for spec in MODEL_POOL_SPECS if include_paid or spec.tier == "free"]
        if is_smart:
            specs.sort(key=lambda s: (s.cost_rank, -s.intelligence_rank, 1 if s.latency_tier == "slow" else 0))

        base_order = [spec.id for spec in specs]
        if is_auto and not is_smart:
            small = "groq/openai/gpt-oss-20b"
            large = "groq/openai/gpt-oss-120b"
            base_order.remove(small)
            base_order.insert(base_order.index(large), small)
        if not is_auto and req_clean:
            if req_clean in base_order:
                base_order.remove(req_clean)
            base_order.insert(0, req_clean)

        now = time.monotonic()
        healthy: list[str] = []
        with self._lock:
            return [
                mid for mid in base_order
                if self._is_provider_configured(self._provider_for_model(mid))
                and self._get_state(mid, now).status == "healthy"
            ]

    def _free_only(self) -> bool:
        fn = self.budget_exceeded_fn
        if fn is None:
            return False
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001 - never block generation on the budget check
            logger.exception("Fallo comprobando el presupuesto diario")
            return False

    @staticmethod
    def _is_paid_model(model_id: str) -> bool:
        clean = (model_id or "").strip()
        spec = next((s for s in MODEL_POOL_SPECS if s.id == clean), None)
        if spec is not None:
            return spec.tier != "free"
        return clean.startswith(("gemini-3.1-pro", "gemini-pro-latest")) or (
            clean.startswith("openrouter/") and not clean.endswith(":free")
        )

    def _budget_aware_candidates(self, requested_model: str) -> list[str]:
        mode = requested_model.strip().lower()
        paid = self._is_paid_model(requested_model)
        include_paid = (mode == "auto-cheap" or paid) and not self._free_only()
        req = "auto" if paid and not include_paid else requested_model
        return self._ordered_candidates(req, include_paid=include_paid)

    def choose_best_model(self, requested_model: str = "auto") -> str:
        """Select the healthiest free/cheap model available right now before starting."""
        cands = self._budget_aware_candidates(requested_model)
        if cands:
            return cands[0]
        low = (requested_model or "").lower()
        return "gemini-3.1-flash-lite" if (low in AUTO_MODES or low in AUTO_SMART_MODES) else requested_model

    def choose_turn_model(self, requested_model: str, *, workload: str) -> str:
        """Select the execution path at the start of a user turn."""
        mode = requested_model.strip().lower()
        automatic = mode in AUTO_MODES or mode in AUTO_SMART_MODES
        if is_agy_cli_model(requested_model):
            preferred = requested_model if normalize_agy_cli_model(requested_model) else "agy-cli/gemini-4-hydrogen-low"
        elif automatic and workload == "chat":
            preferred = "agy-cli/gemini-4-neon-medium" if mode in AUTO_SMART_MODES else "agy-cli/gemini-4-hydrogen-low"
        else:
            preferred = ""
        if preferred and self.agy_quota and self.agy_quota.is_available(preferred):
            return preferred
        if automatic or preferred:
            if workload != "chat" and mode != "auto-cheap":
                return "auto-smart"
            return requested_model if automatic else "auto"
        return requested_model

    def record_agy_failure(self, model: str, error: Exception) -> None:
        if self.agy_quota is not None:
            self.agy_quota.record_failure(model, error)

    def is_under_quota_pressure(self) -> bool:
        """Return True when primary fast/free models are actively throttled or exhausted."""
        now = time.monotonic()
        throttled = 0
        with self._lock:
            for mid in (
                "gemini-3.1-flash-lite",
                "gemini-3.1-flash-lite-preview",
                "gemini-flash-lite-latest",
                "gemini-3.5-flash-lite",
            ):
                if not self._is_provider_configured(self._provider_for_model(mid)):
                    continue
                st = self._get_state(mid, now)
                if st.status in {"rpm_cooldown", "daily_exhausted", "overloaded_503"}:
                    throttled += 1
        return throttled >= 2

    def get_quota_snapshot(self) -> dict[str, Any]:
        """Return live per-model health, retry countdowns, and provider configuration for UI/API/Chat."""
        now = time.monotonic()
        models_out: list[dict[str, Any]] = []
        healthy_free = 0
        under_pressure = self.is_under_quota_pressure()

        with self._lock:
            for spec in MODEL_POOL_SPECS:
                configured = self._is_provider_configured(spec.provider)
                if not configured:
                    models_out.append(
                        {
                            "id": spec.id,
                            "provider": spec.provider,
                            "label": spec.label,
                            "tier": spec.tier,
                            "quota_note": spec.quota_note,
                            "status": "unconfigured",
                            "cooldown_remaining_sec": 0,
                            "calls_today": 0,
                            "successes_today": 0,
                            "errors_429": 0,
                            "errors_503": 0,
                            "last_latency_ms": 0,
                            "last_error": "",
                        }
                    )
                    continue

                st = self._get_state(spec.id, now)
                rem = max(0, int(round(st.cooldown_until - now))) if st.cooldown_until > now else 0
                if st.status == "healthy" and spec.tier == "free":
                    healthy_free += 1
                models_out.append(
                    {
                        "id": spec.id,
                        "provider": spec.provider,
                        "label": spec.label,
                        "tier": spec.tier,
                        "quota_note": spec.quota_note,
                        "status": st.status,
                        "cooldown_remaining_sec": rem,
                        "calls_today": st.calls_today,
                        "successes_today": st.successes_today,
                        "errors_429": st.errors_429_today,
                        "errors_503": st.errors_503_today,
                        "last_latency_ms": st.last_latency_ms,
                        "last_error": st.last_error,
                    }
                )

        rec_id = self.choose_best_model("auto")
        rec_spec = _POOL_BY_ID.get(rec_id)
        return {
            "recommended_model": rec_id,
            "recommended_label": rec_spec.label if rec_spec else rec_id,
            "under_pressure": under_pressure,
            "healthy_free_count": healthy_free,
            "last_model_used": self.last_model_used,
            "last_provider_used": self.last_provider_used,
            "providers": {
                "google": {"configured": self.gemini_client is not None, "free_tier": True},
                "groq": {"configured": self.groq_client is not None, "free_tier": True},
                "openrouter": {"configured": self.openrouter_client is not None, "free_tier": True},
            },
            "models": models_out,
        }

    def make_user_message(self, text: str) -> Any:
        if self.gemini_client is not None:
            return self.gemini_client.make_user_message(text)
        return {"role": "user", "content": text}

    def make_model_message(self, text: str, raw_content: Any = None) -> Any:
        if self.gemini_client is not None and isinstance(raw_content, types.Content):
            return raw_content
        if isinstance(raw_content, dict):
            return raw_content
        if self.gemini_client is not None:
            return self.gemini_client.make_model_message(text, raw_content)
        return {"role": "assistant", "content": text}

    def make_tool_results_message(self, calls: list[ToolCallRequest], results: list[dict[str, Any]]) -> Any:
        # Keep dual-compatible wrapper if we also want OpenAI fallback seamlessly inside a tool loop.
        if self.gemini_client is not None:
            return {
                "_gemini_calls": {"calls": list(calls), "results": list(results)},
                "role": "user",
                "_tool_result_batch": [
                    {"call_id": c.id, "name": c.name, "result": r}
                    for c, r in zip(calls, results, strict=True)
                ],
            }
        return [
            {"_tool_result": {"name": c.name, "result": r, "call_id": c.id}}
            for c, r in zip(calls, results, strict=True)
        ]

    def _expand_messages_for_openai(self, messages: list[Any]) -> list[Any]:
        expanded: list[Any] = []
        for m in messages:
            if isinstance(m, dict) and "_tool_result_batch" in m:
                for item in m["_tool_result_batch"]:
                    expanded.append({"_tool_result": item})
            elif isinstance(m, list):
                expanded.extend(m)
            else:
                expanded.append(m)
        return expanded

    def generate(
        self,
        *,
        model: str,
        system_instruction: str,
        messages: list[Any],
        tools: list[ToolSpec] | None = None,
        max_output_tokens: int = 1024,
        thinking_budget: int | None = 0,
        on_token: Callable[[str], None] | None = None,
    ) -> LLMTurnResult:
        mode = model.strip().lower()
        if tools and mode in AUTO_MODES - {"auto-cheap"}:
            model = "auto-smart"
        candidates = self._budget_aware_candidates(model)
        if tools:
            candidates = [mid for mid in candidates if mid not in _POOL_BY_ID or _POOL_BY_ID[mid].supports_tools]
        if not candidates:
            raise RuntimeError("No hay modelos LLM disponibles con la cuota y la configuración actuales.")

        last_exc: Exception | None = None
        attempted_errors: list[str] = []
        for target_model in candidates:
            with self._lock:
                if self._get_state(target_model).status != "healthy":
                    continue
            provider = self._provider_for_model(target_model)
            # Gemma 4 models emit built-in hidden reasoning tokens; bump budget so visible reply isn't empty.
            eff_max_tokens = max(max_output_tokens, 2048) if target_model.startswith("gemma-4") else max_output_tokens
            t0 = time.perf_counter()
            emitted_any = False

            def _guarded_token(delta: str) -> None:
                nonlocal emitted_any
                emitted_any = True
                if on_token is not None:
                    on_token(delta)

            cb = _guarded_token if on_token is not None else None
            try:
                if provider == "google":
                    assert self.gemini_client is not None
                    gem_msgs = _ensure_portable_to_gemini_messages(messages)
                    google_args = {
                        "model": target_model,
                        "system_instruction": system_instruction,
                        "tools": tools,
                        "max_output_tokens": eff_max_tokens,
                        "thinking_budget": thinking_budget,
                        "single_model_attempt": True,
                        "on_token": cb,
                    }
                    try:
                        res = self.gemini_client.generate(messages=gem_msgs, **google_args)
                    except Exception as exc:
                        if emitted_any or not _missing_gemini_tool_signature(exc):
                            raise
                        compatible = _ensure_portable_to_gemini_messages(messages, bridge_unsigned_native=True)
                        if compatible == gem_msgs:
                            raise
                        res = self.gemini_client.generate(messages=compatible, **google_args)
                elif provider == "groq":
                    assert self.groq_client is not None
                    res = self.groq_client.generate(
                        model=target_model,
                        system_instruction=system_instruction,
                        messages=self._expand_messages_for_openai(messages),
                        tools=tools,
                        max_output_tokens=eff_max_tokens,
                        thinking_budget=thinking_budget,
                        on_token=cb,
                    )
                elif provider == "openrouter":
                    assert self.openrouter_client is not None
                    res = self.openrouter_client.generate(
                        model=target_model,
                        system_instruction=system_instruction,
                        messages=self._expand_messages_for_openai(messages),
                        tools=tools,
                        max_output_tokens=eff_max_tokens,
                        thinking_budget=thinking_budget,
                        on_token=cb,
                    )
                else:
                    continue

                latency_ms = int((time.perf_counter() - t0) * 1000)
                headers = self.groq_client.last_rate_headers if provider == "groq" and self.groq_client else {}
                self._record_success(target_model, provider, latency_ms, headers)
                res.model_used = target_model
                return res
            except ProviderHTTPError as exc:
                last_exc = exc
                if not emitted_any and (
                    exc.status_code == 413 or "context_length_exceeded" in str(exc).lower()
                ):
                    attempted_errors.append(f"{target_model}=request_too_large")
                    continue
                kind, _ = self._record_failure(target_model, exc)
                if kind == "fatal" or emitted_any:
                    raise
                attempted_errors.append(f"{target_model}={kind}")
                continue
            except Exception as exc:
                last_exc = exc
                kind, _ = self._record_failure(target_model, exc)
                if kind == "fatal" or emitted_any:
                    raise
                attempted_errors.append(f"{target_model}={kind}")
                continue

        if attempted_errors:
            summary = ", ".join(attempted_errors[:8])
            raise RuntimeError(
                f"429 RESOURCE_EXHAUSTED: Sin modelos disponibles tras probar {len(attempted_errors)} candidatos "
                f"({summary}). Revisa /cuota o añade una API gratuita de Groq/OpenRouter en Configuración."
            ) from last_exc
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("429 RESOURCE_EXHAUSTED: Todos los modelos del pool están agotados o en enfriamiento.")

    def _google_media_model(self, model: str) -> str:
        """Concrete Gemini model id for multimodal calls (STT / vision).

        `model` may be a router mode such as "auto" (GEMINI_MODEL=auto) or a non-Google
        model; neither can be sent to the Gemini API, so pick a real Gemini model instead.
        """
        clean = (model or "").strip()
        low = clean.lower()
        if clean and low not in AUTO_MODES and low not in AUTO_SMART_MODES and self._provider_for_model(clean) == "google":
            return clean
        try:
            for cand in self._ordered_candidates("auto"):
                if self._provider_for_model(cand) == "google" and cand.startswith("gemini"):
                    return cand
        except Exception:
            pass
        return "gemini-flash-lite-latest"

    def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        mime_type: str = "audio/ogg",
        model: str = "gemini-flash-lite-latest",
    ) -> str:
        if self.gemini_client is None:
            raise TranscriptionError("Se necesita GEMINI_API_KEY para transcribir audio nativamente.")
        return self.gemini_client.transcribe_audio(
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            model=self._google_media_model(model),
        )

    def analyze_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        prompt: str = "",
        model: str = "gemini-flash-lite-latest",
    ) -> str:
        if self.gemini_client is None:
            raise RuntimeError("Se necesita GEMINI_API_KEY para analizar imágenes con Gemini Vision.")
        chosen = self._google_media_model(model)
        return self.gemini_client.analyze_image(
            image_bytes=image_bytes,
            mime_type=mime_type,
            prompt=prompt,
            model=chosen,
        )

    def embed_text(self, text: str) -> list[float]:
        if self.gemini_client is not None:
            return self.gemini_client.embed_text(text)
        from src.core.embeddings import local_semantic_vector

        return local_semantic_vector(text)
