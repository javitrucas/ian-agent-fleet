"""CI gate for the routing eval dataset (evals/routing_cases.yaml)."""

from __future__ import annotations

from evals.routing import evaluate_routing, summarize


def test_routing_dataset_has_no_failures() -> None:
    results = evaluate_routing()
    assert len(results) >= 40
    failures = [r for r in results if r.outcome == "fail"]
    assert not failures, summarize(results)


def test_routing_exact_rate_does_not_regress() -> None:
    results = evaluate_routing()
    exact = sum(1 for r in results if r.outcome == "pass") / len(results)
    # Raise this floor when the router improves; never lower it to make a change pass.
    assert exact >= 0.85, summarize(results)
