"""Turn-level latency tracing and DevTools waterfall span collector."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from src.core.agent_catalog import estimate_cost_usd


@dataclass
class TraceSpan:
    """Single timed span within a conversation turn."""

    span_id: str
    name: str
    kind: str  # "routing" | "llm" | "tool" | "agent" | "tts"
    agent: str
    start_ms: int
    duration_ms: int
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = ""
    status: str = "ok"
    detail: str = ""
    input: Any = None
    output: Any = None
    image: bytes | None = None  # JPEG of what was on screen; only for the exporter

    def to_dict(self) -> dict[str, Any]:
        return {
            "span_id": self.span_id,
            "name": self.name,
            "kind": self.kind,
            "agent": self.agent,
            "start_ms": self.start_ms,
            "duration_ms": self.duration_ms,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "model": self.model,
            "status": self.status,
            "detail": self.detail,
            **{key: getattr(self, key) for key in ("input", "output", "image") if getattr(self, key) is not None},
        }


class TurnTracer:
    """Thread-safe per-turn span recorder measuring TTFT, total latency, and token/cost spans."""

    def __init__(self, *, turn_id: str, session_id: str, user_message: str) -> None:
        self.turn_id = turn_id
        self.session_id = session_id
        self.user_message = (user_message or "").strip()[:200]
        self._t0 = time.perf_counter()
        self.started_at_unix_ms = int(time.time() * 1000)
        self._lock = threading.Lock()
        self._spans: list[TraceSpan] = []
        self._ttft_ms: int | None = None
        self._seq = 0
        self.route_kind: str = "multi_agent"
        self.routed_agent: str = "orchestrator"
        self.status: str = "ok"

    def elapsed_ms(self) -> int:
        return max(0, int(round((time.perf_counter() - self._t0) * 1000)))

    def mark_first_token(self) -> int | None:
        with self._lock:
            if self._ttft_ms is None:
                self._ttft_ms = self.elapsed_ms()
            return self._ttft_ms

    def start_offset_ms(self) -> int:
        return self.elapsed_ms()

    def record_span(
        self,
        *,
        name: str,
        kind: str,
        agent: str,
        start_ms: int,
        duration_ms: int | None = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        model: str = "",
        status: str = "ok",
        detail: str = "",
        input: Any = None,
        output: Any = None,
        image: bytes | None = None,
    ) -> TraceSpan:
        with self._lock:
            self._seq += 1
            now_ms = self.elapsed_ms()
            dur = max(0, int(duration_ms if duration_ms is not None else max(0, now_ms - start_ms)))
            span = TraceSpan(
                span_id=f"sp_{self._seq}",
                name=name,
                kind=kind,
                agent=agent,
                start_ms=max(0, int(start_ms)),
                duration_ms=dur,
                tokens_in=int(tokens_in or 0),
                tokens_out=int(tokens_out or 0),
                model=model or "",
                status=status or "ok",
                detail=(detail or "")[:200],
                input=input,
                output=output,
                image=image,
            )
            self._spans.append(span)
            return span

    def finalize(self) -> dict[str, Any]:
        with self._lock:
            total_ms = self.elapsed_ms()
            ttft_ms = self._ttft_ms if self._ttft_ms is not None else total_ms
            spans_sorted = sorted(self._spans, key=lambda s: (s.start_ms, s.span_id))
            llm_spans = [s for s in spans_sorted if s.kind == "llm"]
            tokens_in = sum(s.tokens_in for s in llm_spans)
            tokens_out = sum(s.tokens_out for s in llm_spans)
            cost_usd = sum(
                estimate_cost_usd(s.model, s.tokens_in, s.tokens_out)
                for s in llm_spans
                if s.model
            )
            return {
                "turn_id": self.turn_id,
                "session_id": self.session_id,
                "started_at_unix_ms": self.started_at_unix_ms,
                "user_message": self.user_message,
                "route": self.route_kind,
                "routed_agent": self.routed_agent,
                "total_ms": total_ms,
                "ttft_ms": ttft_ms,
                "llm_calls": len(llm_spans),
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "estimated_cost_usd": round(cost_usd, 6),
                "status": self.status,
                "spans": [s.to_dict() for s in spans_sorted],
            }
