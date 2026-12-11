"""Live behaviour evals: run real prompts through the whole fleet and check what happened.

The LLM is real (uses your .env keys); every integration is simulated and all state goes to
a temporary folder, so nothing touches your calendar, mail, vault or database. Actions that
need approval stay pending and are never executed.

Usage:
    python -m evals.live                 # all cases
    python -m evals.live --case gasto_mes --judge
Results are written to evals/results/<timestamp>.json.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from src.config import Settings
from src.factory import build_app_container

CASES_PATH = Path(__file__).with_name("agent_cases.yaml")
RESULTS_DIR = Path(__file__).with_name("results")

_JUDGE_SYSTEM = (
    "Eres un evaluador estricto de un asistente personal. Recibes la petición, la respuesta y un criterio. "
    'Devuelve SOLO JSON: {"score": 1-5, "reason": "<una frase>"}. 5 = cumple el criterio por completo.'
)


def _sandbox_settings(base: Settings, root: Path) -> Settings:
    return dataclasses.replace(
        base,
        db_path=root / "data" / "eval.db",
        vault_path=root / "vault",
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


def _check(case: dict[str, Any], result: Any) -> list[str]:
    problems: list[str] = []
    agents = set(result.agents_used)
    tools = {t.tool_name for t in result.tools_executed}
    if case.get("agents_any") and not agents & set(case["agents_any"]):
        problems.append(f"agentes {sorted(agents)} no incluyen ninguno de {case['agents_any']}")
    if case.get("tools_any") and not tools & set(case["tools_any"]):
        problems.append(f"herramientas {sorted(tools)} no incluyen ninguna de {case['tools_any']}")
    forbidden = tools & set(case.get("forbid_tools") or [])
    if forbidden:
        problems.append(f"usó herramientas prohibidas: {sorted(forbidden)}")
    if case.get("confirmation") and not result.pending_confirmations:
        problems.append("debía quedar pendiente de confirmación y no lo hizo")
    if not (result.reply or "").strip():
        problems.append("respuesta vacía")
    return problems


def _judge(container: Any, case: dict[str, Any], reply: str) -> dict[str, Any]:
    llm = container.orchestrator.llm_client
    model = getattr(llm, "choose_best_model", lambda m: m)("auto")
    turn = llm.generate(
        model=model,
        system_instruction=_JUDGE_SYSTEM,
        messages=[
            llm.make_user_message(
                f"PETICIÓN:\n{case['prompt']}\n\nRESPUESTA:\n{reply[:4000]}\n\nCRITERIO:\n{case['rubric']}"
            )
        ],
        tools=None,
        max_output_tokens=200,
        thinking_budget=0,
    )
    raw = (turn.text or "").strip()
    try:
        return json.loads(raw[raw.find("{") : raw.rfind("}") + 1])
    except ValueError:
        return {"score": None, "reason": f"respuesta del juez no válida: {raw[:120]}"}


def run(case_ids: list[str] | None = None, judge: bool = False) -> dict[str, Any]:
    cases = yaml.safe_load(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    if case_ids:
        cases = [c for c in cases if c["id"] in case_ids]
    base = Settings.from_env()
    if base.use_mock_llm:
        print("⚠️  USE_MOCK_LLM=true: los evals en vivo necesitan un LLM real.", file=sys.stderr)

    report: dict[str, Any] = {"started_at": datetime.now().isoformat(timespec="seconds"), "cases": []}
    with tempfile.TemporaryDirectory(prefix="ian-evals-") as tmp:
        container = build_app_container(_sandbox_settings(base, Path(tmp)))
        try:
            for case in cases:
                t0 = time.perf_counter()
                session = f"eval:{case['id']}:{int(time.time())}"
                try:
                    result = container.orchestrator.handle_user_message(session, case["prompt"])
                    problems = _check(case, result)
                    entry: dict[str, Any] = {
                        "id": case["id"],
                        "ok": not problems,
                        "problems": problems,
                        "agents": result.agents_used,
                        "tools": [t.tool_name for t in result.tools_executed],
                        "pending_confirmations": len(result.pending_confirmations),
                        "tokens": {"in": result.input_tokens, "out": result.output_tokens},
                        "reply": result.reply[:1500],
                    }
                    if judge and case.get("rubric"):
                        entry["judge"] = _judge(container, case, result.reply)
                except Exception as exc:  # noqa: BLE001 - one broken case must not stop the run
                    entry = {"id": case["id"], "ok": False, "problems": [f"excepción: {exc}"]}
                entry["seconds"] = round(time.perf_counter() - t0, 2)
                report["cases"].append(entry)
                mark = "✅" if entry["ok"] else "❌"
                judge_txt = f" · juez {entry['judge'].get('score')}" if entry.get("judge") else ""
                print(f"{mark} {case['id']} ({entry['seconds']} s){judge_txt}")
                for p in entry.get("problems", []):
                    print(f"     - {p}")
        finally:
            container.db.close()

    passed = sum(1 for c in report["cases"] if c["ok"])
    report["summary"] = {"passed": passed, "total": len(report["cases"])}
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{passed}/{len(report['cases'])} casos correctos · informe en {out}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Evals en vivo de la flota")
    parser.add_argument("--case", action="append", help="id de caso (repetible)")
    parser.add_argument("--judge", action="store_true", help="puntúa cada respuesta con un juez LLM")
    args = parser.parse_args()
    report = run(args.case, judge=args.judge)
    return 0 if report["summary"]["passed"] == report["summary"]["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
