"""Worker for compare_fleets.py: runs ONE fleet version inside its own checkout.

It is started by the driver with the checkout as cwd and talks JSON lines over stdin and a private
copy of stdout (everything the app prints or logs goes to stderr). Each request is one user turn.

Experimental controls applied here, without touching agent code:
* Model pinned: ResilientLLMRouter.generate is replaced so every generation goes to PIN_MODEL with
  single_model_attempt=True (no Gemma/OpenRouter/Groq/agy fallback). 429/503 → retry the SAME model
  with growing waits; retries and waited seconds are logged per call.
* Daily quota exhausted or an unrecoverable LLM error → the turn is marked invalid (the fleet's own
  error handling may still have produced a degraded reply; that reply must not be scored).
* agy bridge / Antigravity SDK disabled (any attempt is logged and invalidates the turn).
* Every call records requested model, called model, tokens, latency, retries and thread, so
  foreground work and the background memory observer can be told apart.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

PIN_MODEL = "gemini-3.1-flash-lite"
MAX_RETRIES = 8
BACKOFF = (10, 20, 40, 60, 90, 120, 120, 120)

_LOCK = threading.Lock()
_CALLS: list[dict[str, Any]] = []
_FLAGS: dict[str, Any] = {"daily_quota": False, "fatal_errors": [], "agy_attempts": 0}


def _classify(exc: Exception) -> str:
    s = str(exc)
    low = s.lower()
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if code == 429 or "429" in s or "resource_exhausted" in low or "rate limit" in low:
        m = re.search(r"retry in ([0-9.]+)s|retryDelay['\"]?: ?['\"]?([0-9.]+)s", s)
        delay = float(m.group(1) or m.group(2)) if m else None
        daily = (
            any(k in low for k in ("perday", "per day", "daily", "free_tier_requests"))
            and "per minute" not in low
            and "perminute" not in low
        ) or (delay is not None and delay >= 300)
        return "daily" if daily else "rpm"
    if code in {500, 502, 503, 504} or any(c in s for c in ("500", "502", "503", "504")) or any(
        k in low for k in ("unavailable", "deadline_exceeded", "timeout", "timed out", "overloaded")
    ):
        return "transient"
    return "fatal"


def _install_controls(repo: Path) -> None:
    import src.core.llm_router as router_mod

    def pinned_generate(self: Any, *, model: str, system_instruction: str, messages: list[Any], tools: Any = None,
                        max_output_tokens: int = 1024, thinking_budget: int | None = 0, on_token: Any = None) -> Any:
        if self.gemini_client is None:
            raise RuntimeError("GEMINI_API_KEY no configurada")
        retries, waited, t_start = 0, 0.0, time.perf_counter()
        emitted = {"any": False}

        def guarded(delta: str) -> None:
            emitted["any"] = True
            on_token(delta)

        while True:
            t0 = time.perf_counter()
            try:
                res = self.gemini_client.generate(
                    model=PIN_MODEL,
                    system_instruction=system_instruction,
                    messages=router_mod._ensure_portable_to_gemini_messages(messages),  # noqa: SLF001
                    tools=tools,
                    max_output_tokens=max_output_tokens,
                    thinking_budget=thinking_budget,
                    single_model_attempt=True,
                    on_token=guarded if on_token is not None else None,
                )
                self.last_model_used, self.last_provider_used = PIN_MODEL, "google"
                _log(kind="generate", requested=model, called=PIN_MODEL, ok=True, retries=retries,
                     retry_wait_s=round(waited, 2), llm_ms=int((time.perf_counter() - t0) * 1000),
                     total_ms=int((time.perf_counter() - t_start) * 1000),
                     tokens_in=int(getattr(res, "input_tokens", 0) or 0),
                     tokens_out=int(getattr(res, "output_tokens", 0) or 0))
                return res
            except Exception as exc:  # noqa: BLE001
                kind = _classify(exc)
                if kind == "daily":
                    _FLAGS["daily_quota"] = True
                if kind in {"rpm", "transient"} and retries < MAX_RETRIES and not emitted["any"]:
                    wait = BACKOFF[retries]
                    retries += 1
                    waited += wait
                    print(f"[worker] {kind} en {PIN_MODEL}, reintento {retries} tras {wait}s", file=sys.stderr, flush=True)
                    time.sleep(wait)
                    continue
                _log(kind="generate", requested=model, called=PIN_MODEL, ok=False, retries=retries,
                     retry_wait_s=round(waited, 2), error_kind=kind, error=str(exc)[:300],
                     streamed_before_error=emitted["any"])
                _FLAGS["fatal_errors"].append(f"{kind}: {str(exc)[:200]}")
                raise

    def pinned_choose(self: Any, requested_model: str = "auto") -> str:  # noqa: ARG001
        return PIN_MODEL

    original_embed = router_mod.ResilientLLMRouter.embed_text

    def logged_embed(self: Any, text: str) -> list[float]:
        t0 = time.perf_counter()
        try:
            return original_embed(self, text)
        finally:
            _log(kind="embed", called="embedding", ok=True, llm_ms=int((time.perf_counter() - t0) * 1000))

    router_mod.ResilientLLMRouter.generate = pinned_generate
    router_mod.ResilientLLMRouter.choose_best_model = pinned_choose
    router_mod.ResilientLLMRouter.is_under_quota_pressure = lambda self: False
    router_mod.ResilientLLMRouter.embed_text = logged_embed

    def no_bridge(*_a: Any, **_k: Any) -> Any:
        _FLAGS["agy_attempts"] += 1
        _log(kind="agy", called="agy-bridge/antigravity", ok=False)
        raise RuntimeError("agy/antigravity desactivado en el experimento")

    for mod_name in ("src.agents.base", "src.agents.orchestrator"):
        mod = __import__(mod_name, fromlist=["x"])
        for attr in ("run_agent_via_agy_bridge", "run_agent_via_antigravity_sdk"):
            if hasattr(mod, attr):
                setattr(mod, attr, no_bridge)
        if hasattr(mod, "check_agy_bridge_health"):
            setattr(mod, "check_agy_bridge_health", lambda *_a, **_k: {"reachable": False, "agy_installed": False})


def _log(**rec: Any) -> None:
    rec["thread"] = threading.current_thread().name
    rec["t"] = time.time()
    with _LOCK:
        _CALLS.append(rec)


def _drain() -> list[dict[str, Any]]:
    with _LOCK:
        out = list(_CALLS)
        _CALLS.clear()
    return out


def _wait_background(timeout: float = 300.0) -> float:
    """Wait for the memory observer (and similar daemon workers) started by the last turn."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        busy = [t for t in threading.enumerate() if t.name in {"memory-observer"} and t.is_alive()]
        if not busy:
            break
        for t in busy:
            t.join(timeout=5)
    return round(time.perf_counter() - t0, 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--env", required=True)
    ap.add_argument("--sandbox", required=True)
    ap.add_argument("--vault-seed", required=True)
    args = ap.parse_args()

    # Private channel to the driver; anything else printed by the app goes to stderr.
    proto = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    repo = Path(args.repo).resolve()
    sys.path.insert(0, str(repo))
    from src.config import Settings  # noqa: E402
    from src.factory import build_app_container  # noqa: E402

    _install_controls(repo)

    sandbox = Path(args.sandbox)
    if not (sandbox / "vault").exists():
        sandbox.mkdir(parents=True, exist_ok=True)
        shutil.copytree(args.vault_seed, sandbox / "vault")
    base = Settings.from_env(env_file=Path(args.env))
    settings = dataclasses.replace(
        base,
        db_path=sandbox / "data" / "eval.db",
        vault_path=sandbox / "vault",
        gemini_model=PIN_MODEL,
        orchestrator_model=PIN_MODEL,
        specialist_model=PIN_MODEL,
        groq_api_key="",
        openrouter_api_key="",
        agy_bridge_url="",
        use_mock_google=True,
        use_mock_spotify=True,
        use_mock_strava=True,
        use_mock_garmin=True,
        use_mock_browser=True,
        use_mock_weather=True,
        use_mock_web_search=True,
        use_mock_maps=True,
        github_token="",
    )
    container = build_app_container(settings)
    db = container.db
    proto.write(json.dumps({"ready": True}) + "\n")

    for line in sys.stdin:
        req = json.loads(line)
        if req.get("op") == "close":
            break
        _drain()
        _FLAGS.update(daily_quota=False, fatal_errors=[], agy_attempts=0)
        session, prompt = req["session"], req["prompt"]
        t0 = time.perf_counter()
        row: dict[str, Any] = {}
        try:
            res = container.orchestrator.handle_user_message(session, prompt)
            row.update(
                reply=res.reply or "",
                agents=sorted(set(res.agents_used or [])),
                tools=[t.tool_name for t in res.tools_executed],
                pending=len(res.pending_confirmations or []),
                app_tokens_in=res.input_tokens,
                app_tokens_out=res.output_tokens,
            )
        except Exception as exc:  # noqa: BLE001
            row.update(reply="", agents=[], tools=[], pending=0, exception=f"{type(exc).__name__}: {exc}"[:400])
        row["seconds"] = round(time.perf_counter() - t0, 2)
        fg_calls = _drain()
        row["observer_wait_s"] = _wait_background()
        bg_calls = _drain()
        with db._lock:  # noqa: SLF001 - eval-only reads
            tr = db._conn.execute(  # noqa: SLF001
                "SELECT turn_id, route_kind, routed_agent, total_ms, llm_calls, tokens_in, tokens_out "
                "FROM turn_traces WHERE session_id=? ORDER BY created_at DESC LIMIT 1",
                (session,),
            ).fetchone()
            runs = db._conn.execute(  # noqa: SLF001
                "SELECT agent_name, model_name, input_tokens, output_tokens FROM agent_runs "
                "WHERE session_id=? AND turn_id=? ORDER BY id",
                (session, tr["turn_id"] if tr else ""),
            ).fetchall()
        row["trace"] = dict(tr) if tr else None
        row["agent_runs"] = [dict(r) for r in runs]
        row["calls_fg"] = fg_calls
        row["calls_bg"] = bg_calls
        row["flags"] = dict(_FLAGS)
        proto.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    db.close()
    proto.write(json.dumps({"closed": True}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
