"""Offline routing eval: runs ``evals/routing_cases.yaml`` through the deterministic fast router.

Outcomes per case:
* ``pass``     – the decision is one of the accepted ones. For Ian's own packages (agenda, notas,
                 finanzas, memoria, musica, entreno) a multi-domain route that includes the expected
                 domain also passes: Ian just preloads one more package, there is no extra hop.
* ``fallback`` – a single domain was expected but the router sent it to Ian without preloading
                 it: correct answer, Ian loads the package itself (one extra step). Reported, not failed.
* ``fail``     – wrong specialist, or plain chat for something that needs data/tools.

Usage:  python -m evals.routing        (exit code 1 if any case fails)
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from src.agents.toolkits import SCOPE_TO_TOOLKIT
from src.core.fast_router import FastPathRouter

CASES_PATH = Path(__file__).with_name("routing_cases.yaml")


@dataclass(frozen=True)
class RoutingResult:
    text: str
    got: str
    expect: tuple[str, ...]
    outcome: str  # pass | fallback | fail
    reason: str


def _label(kind: str, agent: str) -> str:
    return f"single_agent:{agent}" if kind == "single_agent" else kind


def evaluate_routing(path: Path = CASES_PATH) -> list[RoutingResult]:
    router = FastPathRouter()
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]
    results: list[RoutingResult] = []
    for case in cases:
        decision = router.classify(case["text"], llm_client=None, use_mock_llm=True)
        got = _label(decision.route_kind, decision.target_agent)
        expect = tuple(case["expect"])
        routed = set(decision.reason.split(":", 1)[1].split(",")) if ":" in decision.reason else set()
        preloaded = any(
            e.startswith("single_agent:") and e.split(":", 1)[1] in SCOPE_TO_TOOLKIT and e.split(":", 1)[1] in routed
            for e in expect
        )
        if got in expect or (got == "multi_agent" and preloaded):
            outcome = "pass"
        elif got == "multi_agent" and any(e.startswith("single_agent:") for e in expect):
            outcome = "fallback"
        else:
            outcome = "fail"
        results.append(RoutingResult(case["text"], got, expect, outcome, decision.reason))
    return results


def summarize(results: list[RoutingResult]) -> str:
    total = len(results)
    counts = {k: sum(1 for r in results if r.outcome == k) for k in ("pass", "fallback", "fail")}
    lines = [
        f"Enrutado: {counts['pass']}/{total} exactos, {counts['fallback']} sin precargar (Ian carga el paquete él), "
        f"{counts['fail']} fallos"
    ]
    for r in results:
        if r.outcome != "pass":
            lines.append(f"  [{r.outcome.upper()}] {r.text!r} -> {r.got} ({r.reason}); esperado {list(r.expect)}")
    return "\n".join(lines)


def main() -> int:
    results = evaluate_routing()
    print(summarize(results))
    return 1 if any(r.outcome == "fail" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
