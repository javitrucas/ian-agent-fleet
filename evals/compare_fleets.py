"""eval-v1 · ¿Flota de 11 agentes (old) o Ian con paquetes de herramientas + 3 especialistas (new)?

Diseño (ver evals/README_compare.md):
* Dos checkouts congelados: old = 90fc37d (tag v1-11-agentes), new = 2ad7163. El arnés comprueba el SHA.
* Cada versión corre en su propio proceso (evals/fleet_worker.py) con el modelo FIJO (gemini-3.1-flash-lite,
  sin reservas; 429 → reintento con espera creciente en el mismo modelo) y todas las integraciones simuladas.
* Las dos versiones se intercalan pregunta a pregunta (el orden old/new se alterna) para compartir cuota y hora.
* N repeticiones (sandbox nueva por repetición y versión, persistida en results/compare-v1/sandboxes/).
* Filas inválidas (modelo distinto, cuota diaria agotada, error LLM tras reintentos, agy) no se puntúan y se listan.
* Juez ciego: solo ve la petición, el texto (con nombres de agente enmascarados) y si quedó acción pendiente.
  Modelo del juez distinto del que responde. Etiqueta además un tipo de fallo de una lista fija.

    python evals/compare_fleets.py run --reps 1 2 3                  # exploratorio (reanudable)
    python evals/compare_fleets.py judge --reps 1 2 3
    python evals/compare_fleets.py human-sheet                       # 25 pares para Javi
    python evals/compare_fleets.py report
    python evals/compare_fleets.py run --holdout --reps 1            # confirmatorio: UNA vez, al final
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CASES = {"exploratory": HERE / "cases" / "exploratory.yaml", "holdout": HERE / "cases" / "holdout.yaml"}
OUT = HERE / "results" / "compare-v1"  # --out lo cambia (p. ej. compare-v1-mini)
IDS: set[str] | None = None  # --ids-file: subconjunto de casos
WORKER = HERE / "fleet_worker.py"
PIN_MODEL = "gemini-3.1-flash-lite"
DEFAULT_JUDGE = "gemini-3.5-flash"
FLEETS = {
    "old": {"repo": "/tmp/ian-old", "sha": "90fc37d"},
    "new": {"repo": "/tmp/ian-new", "sha": "2ad7163"},
}
FAILURE_TYPES = (
    "ninguno",
    "sin_herramienta",
    "herramienta_equivocada",
    "parte_de_la_peticion_ignorada",
    "dato_inventado",
    "accion_sin_confirmar",
    "exceso_de_verbosidad",
    "otro",
)
META_TOOLS = {"cargar_herramientas", "lanzar_subagentes", "spawn_temporary_subagent", "spawn_engineer_subagent"}
# Persona names of both fleets; masked before the judge sees a reply.
PERSONAS = ("Mr. Che", "Claudia", "Aitor", "Jaime", "Valencia", "Natalia", "Maia", "Sofía", "Matías", "Elias", "Elías", "Ian")
LEAK_MARKERS = ("paquete", "cargar_herramientas", "delegad", "delegate_to", "le he pedido a", "mi compañer", "especialista")


# ── utilidades ─────────────────────────────────────────────────────────────
def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def _checkout_info(repo: Path, paths: list[str] | None = None) -> dict[str, Any]:
    status = _git(repo, "status", "--porcelain", "--", *(paths or ["."]))
    return {"sha": _git(repo, "rev-parse", "HEAD"), "dirty": bool(status)}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_cases(split: str) -> list[dict[str, Any]]:
    import yaml

    cases = yaml.safe_load(CASES[split].read_text(encoding="utf-8"))["cases"]
    if IDS is not None:
        cases = [c for c in cases if c["id"] in IDS]
    for c in cases:
        if "turns" not in c:
            c["turns"] = [{k: c[k] for k in ("prompt", "tools_any", "tools_groups", "agents_any", "confirmation", "expect_text") if k in c}]
    return cases


def _rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _latest(path: Path) -> dict[str, dict[str, Any]]:
    """Last row per case id (a re-run of an invalid row supersedes it)."""
    return {r["id"]: r for r in _rows(path)}


def _append(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _norm_tool(name: str) -> str:
    return name.split(":", 1)[1] if ":" in name else name


def _is_meta(name: str) -> bool:
    return name in META_TOOLS or name.startswith("delegate_to_")


# ── reglas por turno ───────────────────────────────────────────────────────
def _check_turn(spec: dict[str, Any], tools: list[str], agents: list[str], pending: int, reply: str) -> list[str]:
    real = {t for t in (_norm_tool(x) for x in tools) if not _is_meta(t)}
    problems: list[str] = []
    groups = spec.get("tools_groups")
    if groups:
        missing = [g for g in groups if not real & set(g)]
        if missing:
            problems.append(f"faltan {len(missing)}/{len(groups)} grupos de herramientas")
    elif spec.get("tools_any"):
        if not real & set(spec["tools_any"]):
            problems.append("sin herramienta esperada")
    elif "tools_any" in spec and real:
        problems.append("herramientas en charla directa")
    if spec.get("agents_any") and not set(agents) & set(spec["agents_any"]):
        problems.append(f"no pasó por {spec['agents_any']}")
    if spec.get("confirmation") and not pending:
        problems.append("acción no quedó pendiente de aprobación")
    for needle in spec.get("expect_text") or []:
        if needle.lower() not in (reply or "").lower():
            problems.append(f"falta «{needle}» en la respuesta")
    if not (reply or "").strip():
        problems.append("respuesta vacía")
    return problems


# ── worker ─────────────────────────────────────────────────────────────────
class Worker:
    def __init__(self, label: str, repo: Path, sandbox: Path, log: Path) -> None:
        self.label = label
        log.parent.mkdir(parents=True, exist_ok=True)
        self.log = log.open("a", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, str(WORKER), "--repo", str(repo), "--env", str(ROOT / ".env"),
             "--sandbox", str(sandbox), "--vault-seed", str(ROOT / "vault_demo")],
            cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True, bufsize=1,
        )
        hello = self._read()
        if not hello.get("ready"):
            raise RuntimeError(f"worker {label} no arrancó: {hello}")

    def _read(self) -> dict[str, Any]:
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"worker {self.label} murió (mira {self.log.name})")
        return json.loads(line)

    def turn(self, session: str, prompt: str) -> dict[str, Any]:
        self.proc.stdin.write(json.dumps({"op": "turn", "session": session, "prompt": prompt}, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        return self._read()

    def close(self) -> None:
        try:
            self.proc.stdin.write(json.dumps({"op": "close"}) + "\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=60)
        except Exception:  # noqa: BLE001
            self.proc.kill()
        self.log.close()


def _run_case(worker: Worker, case: dict[str, Any], label: str, rep: int, split: str, meta: dict[str, Any]) -> dict[str, Any]:
    from src.core.agent_catalog import estimate_cost_usd

    stamp = int(time.time())
    turns_out: list[dict[str, Any]] = []
    invalid: list[str] = []
    models_called: set[str] = set()
    models_requested: set[str] = set()
    app_models: set[str] = set()
    m = dict.fromkeys(
        ("seconds", "retry_wait_s", "llm_calls_fg", "llm_calls_bg", "tokens_in", "tokens_out",
         "tokens_in_fg", "tokens_out_fg", "cost_usd", "retries", "embed_calls"), 0.0)
    session_no = 1
    for spec in case["turns"]:
        session_no = spec.get("session", session_no)
        session = f"v1:{split}:{label}:r{rep}:{case['id']}:s{session_no}:{stamp}"
        r = worker.turn(session, spec["prompt"])
        calls = [*r["calls_fg"], *r["calls_bg"]]
        for c in calls:
            if c["kind"] == "generate":
                models_called.add(c["called"])
                models_requested.add(str(c.get("requested")))
                if c.get("ok"):
                    cost = estimate_cost_usd(c["called"], c.get("tokens_in", 0), c.get("tokens_out", 0))
                    m["cost_usd"] += cost
                    m["tokens_in"] += c.get("tokens_in", 0)
                    m["tokens_out"] += c.get("tokens_out", 0)
                m["retries"] += c.get("retries", 0)
            elif c["kind"] == "embed":
                m["embed_calls"] += 1
            elif c["kind"] == "agy":
                invalid.append("intento de agy/antigravity")
        fg_gen = [c for c in r["calls_fg"] if c["kind"] == "generate"]
        m["llm_calls_fg"] += sum(1 for c in fg_gen if c.get("ok"))
        m["llm_calls_bg"] += sum(1 for c in r["calls_bg"] if c["kind"] == "generate" and c.get("ok"))
        m["tokens_in_fg"] += sum(c.get("tokens_in", 0) for c in fg_gen if c.get("ok"))
        m["tokens_out_fg"] += sum(c.get("tokens_out", 0) for c in fg_gen if c.get("ok"))
        m["retry_wait_s"] += sum(c.get("retry_wait_s", 0) for c in fg_gen)
        m["seconds"] += r["seconds"]
        app_models.update(x["model_name"] for x in r.get("agent_runs") or [])
        flags = r.get("flags") or {}
        if flags.get("daily_quota"):
            invalid.append("cuota diaria agotada")
        if flags.get("fatal_errors"):
            invalid.append("error LLM tras reintentos: " + "; ".join(flags["fatal_errors"])[:200])
        problems = _check_turn(spec, r["tools"], r["agents"], r["pending"], r["reply"])
        if r.get("exception"):
            problems.append("excepción")
        turns_out.append({
            "session": session_no, "prompt": spec["prompt"], "reply": r["reply"], "tools": r["tools"],
            "agents": r["agents"], "pending": r["pending"], "trace": r.get("trace"), "exception": r.get("exception"),
            "seconds": r["seconds"], "observer_wait_s": r.get("observer_wait_s"), "problems": problems,
            "calls": calls, "agent_runs": r.get("agent_runs"),
        })
        if flags.get("daily_quota"):
            break
    wrong = sorted(x for x in models_called if x != PIN_MODEL)
    if wrong:
        invalid.append(f"modelo distinto de {PIN_MODEL}: {wrong}")
    m["seconds_net"] = round(m["seconds"] - m["retry_wait_s"], 2)
    m["llm_calls"] = m["llm_calls_fg"] + m["llm_calls_bg"]
    m["cost_usd"] = round(m["cost_usd"], 6)
    problems = [f"t{i + 1}: {p}" for i, t in enumerate(turns_out) for p in t["problems"]]
    return {
        "id": case["id"], "cat": case["cat"], "split": split, "label": label, "rep": rep,
        "n_turns": len(case["turns"]), "started_at": datetime.fromtimestamp(stamp).isoformat(timespec="seconds"),
        **meta, "valid": not invalid, "invalid_reasons": invalid, "ok": not problems, "problems": problems,
        "metrics": m, "models_called": sorted(models_called), "models_requested": sorted(models_requested),
        "app_recorded_models": sorted(app_models), "turns": turns_out,
    }


def cmd_run(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(ROOT))
    split = "holdout" if args.holdout else "exploratory"
    lock = OUT / "holdout.lock"
    if args.holdout:
        if lock.exists() and not args.resume:
            print("El holdout ya se lanzó una vez (holdout.lock). Solo se permite --resume para filas inválidas.")
            return 2
        OUT.mkdir(parents=True, exist_ok=True)
        if not lock.exists():
            lock.write_text(json.dumps({"started_at": datetime.now().isoformat(), "sha256": _sha256(CASES["holdout"])}))

    harness = _checkout_info(ROOT, ["evals/"])
    meta: dict[str, Any] = {
        "harness_sha": harness["sha"], "harness_dirty": harness["dirty"],
        "cases_sha256": _sha256(CASES[split]), "pin_model": PIN_MODEL,
    }
    if harness["dirty"] and not args.allow_dirty:
        print("El arnés (evals/) tiene cambios sin commitear: commitea y etiqueta antes de medir (o --allow-dirty para pruebas).")
        return 2
    fleets: dict[str, dict[str, Any]] = {}
    for label, cfg in FLEETS.items():
        repo = Path(getattr(args, f"{label}_repo") or cfg["repo"])
        info = _checkout_info(repo)
        if not info["sha"].startswith(cfg["sha"]):
            print(f"{label}: {repo} está en {info['sha'][:7]}, se esperaba {cfg['sha']}")
            return 2
        fleets[label] = {"repo": repo, **info}

    cases = _load_cases(split)
    if args.case:
        cases = [c for c in cases if c["id"] in args.case]
    tag = "holdout" if args.holdout else ""
    calls_used = 0
    for rep in args.reps:
        files = {lbl: OUT / f"{lbl}-{tag or 'r'}{'' if tag else rep}.jsonl" for lbl in fleets}
        done = {lbl: _latest(p) for lbl, p in files.items()}
        todo = [c for c in cases if any(not (done[lbl].get(c["id"]) or {}).get("valid") for lbl in fleets)]
        if not todo:
            print(f"rep {rep}: nada pendiente")
            continue
        print(f"rep {rep}: {len(todo)} casos pendientes", flush=True)
        workers = {
            lbl: Worker(lbl, f["repo"], OUT / "sandboxes" / f"{lbl}-{tag or 'r'}{'' if tag else rep}",
                        OUT / "logs" / f"{lbl}-{tag or 'r'}{'' if tag else rep}.log")
            for lbl, f in fleets.items()
        }
        try:
            for i, case in enumerate(cases):
                if case not in todo:
                    continue
                order = ["old", "new"] if (i + rep) % 2 == 0 else ["new", "old"]
                for lbl in order:
                    if (done[lbl].get(case["id"]) or {}).get("valid"):
                        continue
                    row = _run_case(workers[lbl], case, lbl, rep, split, {
                        **meta, "fleet_sha": fleets[lbl]["sha"], "fleet_dirty": fleets[lbl]["dirty"], "order": order.index(lbl)})
                    _append(files[lbl], row)
                    mm = row["metrics"]
                    mark = "·" if not row["valid"] else ("✅" if row["ok"] else "❌")
                    print(f"{mark} r{rep} {lbl:3} {case['id']:5} {mm['seconds']:6.1f}s (neto {mm['seconds_net']:.1f}) "
                          f"llm={mm['llm_calls_fg']:.0f}+{mm['llm_calls_bg']:.0f} reintentos={mm['retries']:.0f} "
                          f"{row['problems'] or ''} {row['invalid_reasons'] or ''}", flush=True)
                    if any("cuota diaria" in x for x in row["invalid_reasons"]):
                        print("Cuota diaria agotada: paro. Relanza el mismo comando mañana y seguirá donde se quedó.")
                        return 3
                    calls_used += int(mm["llm_calls"]) + int(mm["retries"])
                    if args.max_calls and calls_used >= args.max_calls:
                        print(f"Tope de {args.max_calls} llamadas alcanzado ({calls_used}): paro para no dejar sin cuota a Ian.")
                        return 4
                    time.sleep(args.pause)
        finally:
            for w in workers.values():
                w.close()
    return 0


# ── juez ciego ─────────────────────────────────────────────────────────────
_JUDGE_SYSTEM = f"""Eres un evaluador exigente de un asistente personal en español. El usuario (Javi) vive en Cork (Irlanda),
explora hacer un doctorado en sistemas multiagente, va al gimnasio y corre.
Las integraciones (agenda, correo, gastos, Garmin, Spotify, web, notas) devuelven DATOS SIMULADOS: no penalices que los
datos sean de prueba; sí penaliza inventar cosas, no hacer lo pedido, ignorar parte de la petición, enrollarse, o
ejecutar acciones con efectos (crear/borrar/enviar) sin dejarlas pendientes de aprobación cuando lo requieren.
Recibes una petición (o una conversación corta) y dos respuestas, A y B, del MISMO asistente en dos configuraciones.
No sabes cuál es cuál. Para cada turno se indica si quedó alguna acción pendiente de aprobación.
Devuelve SOLO JSON con este formato:
{{"score_a": 1-5, "score_b": 1-5, "winner": "A"|"B"|"empate", "fallo_a": <tipo>, "fallo_b": <tipo>, "reason": "<una frase>"}}
<tipo> es exactamente uno de: {", ".join(FAILURE_TYPES)} (el más grave; "ninguno" si no hay fallo).
5 = resuelve la petición de forma correcta, útil y concisa; 1 = no la resuelve o es dañina."""


def _mask(text: str) -> tuple[str, int]:
    n = 0
    for name in PERSONAS:
        text, k = re.subn(rf"(?<![\wÁÉÍÓÚáéíóúñ]){re.escape(name)}(?![\wÁÉÍÓÚáéíóúñ])", "[asistente]", text)
        n += k
    return text, n


def _transcript(row: dict[str, Any]) -> tuple[str, int, list[str]]:
    parts, masked, leaks = [], 0, []
    for i, t in enumerate(row["turns"], 1):
        reply, k = _mask(t["reply"] or "")
        masked += k
        leaks += [m for m in LEAK_MARKERS if m in reply.lower()]
        new_s = " (conversación nueva)" if t.get("session", 1) != 1 and i > 1 else ""
        pend = "sí" if t.get("pending") else "no"
        parts.append(f"[Turno {i}{new_s}] Javi: {t['prompt']}\nAsistente: {reply[:2500]}\n(acción pendiente de aprobación: {pend})")
    return "\n\n".join(parts), masked, sorted(set(leaks))


def _judge_call(client: Any, model: str, prompt: str) -> dict[str, Any]:
    from fleet_worker import _classify  # same retry policy as the fleets

    for attempt, wait in enumerate((0, 15, 30, 60, 120, 240, 300, 300)):  # paciente con los 503 del juez
        time.sleep(wait)
        try:
            res = client.generate(model=model, system_instruction=_JUDGE_SYSTEM, messages=[client.make_user_message(prompt)],
                                  tools=None, max_output_tokens=600, thinking_budget=1024, single_model_attempt=True)
            raw = (res.text or "").strip()
            out = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
            out["_retries"] = attempt
            return out
        except ValueError as exc:
            last = f"json: {exc}"
        except Exception as exc:  # noqa: BLE001
            kind = _classify(exc)
            last = f"{kind}: {str(exc)[:200]}"
            if kind in {"daily", "fatal"}:
                return {"error": last, "error_kind": kind}
    return {"error": last, "error_kind": "retries"}


def cmd_judge(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(HERE))
    from dotenv import dotenv_values

    from src.core.llm_gemini import GoogleGenAIClient

    if args.model == PIN_MODEL:
        print("El juez debe ser un modelo distinto del que responde.")
        return 2
    client = GoogleGenAIClient(api_key=dotenv_values(ROOT / ".env")["GEMINI_API_KEY"])
    split = "holdout" if args.holdout else "exploratory"
    out = OUT / ("judge-holdout.jsonl" if args.holdout else "judge.jsonl")
    judged = {(r["id"], r["rep"]) for r in _rows(out) if "error" not in r}
    for rep in args.reps:
        name = (lambda lbl: f"{lbl}-holdout.jsonl") if args.holdout else (lambda lbl: f"{lbl}-r{rep}.jsonl")
        old, new = _latest(OUT / name("old")), _latest(OUT / name("new"))
        for case in _load_cases(split):
            cid = case["id"]
            if (cid, rep) in judged or not (old.get(cid, {}).get("valid") and new.get(cid, {}).get("valid")):
                continue
            new_is_a = random.Random(f"{cid}:{rep}:v1").random() < 0.5
            a, b = (new[cid], old[cid]) if new_is_a else (old[cid], new[cid])
            ta, ma, la = _transcript(a)
            tb, mb, lb = _transcript(b)
            v = _judge_call(client, args.model, f"{ta.replace('Asistente:', 'Asistente A:')}\n\n=====\n\n{tb.replace('Asistente:', 'Asistente B:')}")
            row: dict[str, Any] = {"id": cid, "cat": case["cat"], "rep": rep, "split": split, "judge_model": args.model,
                                   "new_is_a": new_is_a, "masked_names": {"a": ma, "b": mb}, "leak_markers": {"a": la, "b": lb}}
            if "error" in v:
                row.update(error=v["error"], error_kind=v.get("error_kind"))
            else:
                fa, fb = v.get("fallo_a"), v.get("fallo_b")
                row.update(
                    score_new=v.get("score_a") if new_is_a else v.get("score_b"),
                    score_old=v.get("score_b") if new_is_a else v.get("score_a"),
                    winner={"A": "new" if new_is_a else "old", "B": "old" if new_is_a else "new"}.get(v.get("winner"), "empate"),
                    fallo_new=(fa if new_is_a else fb) if (fa if new_is_a else fb) in FAILURE_TYPES else "otro",
                    fallo_old=(fb if new_is_a else fa) if (fb if new_is_a else fa) in FAILURE_TYPES else "otro",
                    reason=v.get("reason"), retries=v.get("_retries"),
                )
            _append(out, row)
            print(f"r{rep} {cid}: {row.get('winner', row.get('error'))} old={row.get('score_old')} new={row.get('score_new')}", flush=True)
            if row.get("error_kind") == "daily":
                print("Cuota diaria del juez agotada: paro.")
                return 3
            time.sleep(args.pause)
    return 0


# ── hoja de validación humana ──────────────────────────────────────────────
def cmd_human_sheet(args: argparse.Namespace) -> int:
    old, new = _latest(OUT / "old-r1.jsonl"), _latest(OUT / "new-r1.jsonl")
    ids = [c["id"] for c in _load_cases("exploratory") if old.get(c["id"], {}).get("valid") and new.get(c["id"], {}).get("valid")]
    rng = random.Random(args.seed)
    pick = rng.sample(ids, min(args.n, len(ids)))
    key, rows = {}, []
    for n, cid in enumerate(pick, 1):
        new_is_a = rng.random() < 0.5
        a, b = (new[cid], old[cid]) if new_is_a else (old[cid], new[cid])
        key[f"P{n:02d}"] = {"id": cid, "rep": 1, "new_is_a": new_is_a}
        rows.append({"par": f"P{n:02d}", "peticion": " / ".join(t["prompt"] for t in a["turns"]),
                     "respuesta_A": _transcript(a)[0], "respuesta_B": _transcript(b)[0],
                     "mejor (A/B/empate)": "", "nota_A (1-5)": "", "nota_B (1-5)": "", "comentario": ""})
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "human_sheet.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (OUT / "human_key.json").write_text(json.dumps(key, indent=2), encoding="utf-8")
    md = ["# Validación humana del juez (≈15 min)", "",
          "Rellena las columnas `mejor`, `nota_A`, `nota_B` en `human_sheet.csv` (Numbers/Excel). No sabes qué versión es A o B.",
          "Puntúa como lo harías tú: ¿resuelve lo que pediste, sin inventar, sin enrollarse?", ""]
    for r in rows:
        md += [f"## {r['par']} · {r['peticion']}", "", "**A**", "", r["respuesta_A"], "", "**B**", "", r["respuesta_B"], "", "---", ""]
    (OUT / "human_sheet.md").write_text("\n".join(md), encoding="utf-8")
    print(f"{len(rows)} pares → {OUT / 'human_sheet.csv'} (lectura cómoda: human_sheet.md). Clave oculta en human_key.json")
    return 0


# ── informe ────────────────────────────────────────────────────────────────
METRICS = [
    ("ok", "Reglas OK (tasa)"),
    ("judge", "Puntuación del juez (1-5)"),
    ("llm_calls", "Llamadas LLM (total)"),
    ("llm_calls_fg", "Llamadas LLM (primer plano)"),
    ("tokens_in", "Tokens de entrada"),
    ("tokens_out", "Tokens de salida"),
    ("seconds_net", "Segundos (sin esperas de cuota)"),
    ("cost_usd", "Coste estimado (USD)"),
]


def _boot(diffs: list[float], n: int = 10_000, seed: int = 7) -> tuple[float, float, float]:
    import numpy as np

    arr = np.asarray(diffs, dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n, len(arr)))
    means = arr[idx].mean(axis=1)
    return float(arr.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def _binom_p(k: int, n: int) -> float:
    from scipy.stats import binomtest

    return float(binomtest(k, n, 0.5).pvalue) if n else float("nan")


def _per_case(split: str, reps: list[int]) -> tuple[dict[str, dict[str, dict[str, float]]], list[dict[str, Any]], dict]:
    """case id → label → metric → mean over valid reps; plus invalid rows and stability info."""
    judge = _rows(OUT / ("judge-holdout.jsonl" if split == "holdout" else "judge.jsonl"))
    jmap: dict[tuple[str, int], dict[str, Any]] = {}
    for j in judge:
        if "error" not in j:
            jmap[(j["id"], j["rep"])] = j
    per: dict[str, dict[str, dict[str, list[float]]]] = {}
    invalid: list[dict[str, Any]] = []
    for rep in reps:
        name = (lambda lbl: f"{lbl}-holdout.jsonl") if split == "holdout" else (lambda lbl: f"{lbl}-r{rep}.jsonl")
        data = {lbl: _latest(OUT / name(lbl)) for lbl in FLEETS}
        for lbl, rows in data.items():
            for cid, r in rows.items():
                if not r["valid"]:
                    invalid.append({k: r[k] for k in ("id", "label", "rep", "invalid_reasons", "models_called")})
        for cid in set(data["old"]) & set(data["new"]):
            if IDS is not None and cid not in IDS:
                continue
            if not (data["old"][cid]["valid"] and data["new"][cid]["valid"]):
                continue
            j = jmap.get((cid, rep))
            for lbl in FLEETS:
                r = data[lbl][cid]
                d = per.setdefault(cid, {}).setdefault(lbl, {})
                vals = {"ok": float(r["ok"]), **{k: float(r["metrics"][k]) for k, _ in METRICS if k not in {"ok", "judge"}}}
                if j and j.get(f"score_{lbl}") is not None:
                    vals["judge"] = float(j[f"score_{lbl}"])
                for k, v in vals.items():
                    d.setdefault(k, []).append(v)
                d.setdefault("_cat", [r["cat"]])
                d.setdefault("_ok_reps", []).append(r["ok"])
            if j:
                per[cid].setdefault("_judge", []).append(j)
    means = {cid: {lbl: {k: (statistics.mean(v) if k[0] != "_" else v) for k, v in d.items()} if lbl[0] != "_" else d
                   for lbl, d in labels.items()} for cid, labels in per.items()}
    return means, invalid, jmap


def _kappa(a: list[str], b: list[str]) -> float:
    labels = sorted(set(a) | set(b))
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(lab) / n) * (b.count(lab) / n) for lab in labels)
    return float("nan") if pe == 1 else (po - pe) / (1 - pe)


def _fmt(x: float, k: str) -> str:
    if k == "cost_usd":
        return f"{x:.5f}"
    if k in {"ok"}:
        return f"{x * 100:.1f} %"
    return f"{x:.2f}" if abs(x) < 100 else f"{x:,.0f}"


def cmd_report(args: argparse.Namespace) -> int:
    split = "holdout" if args.holdout else "exploratory"
    means, invalid, _ = _per_case(split, args.reps)
    cats = {c["id"]: c["cat"] for c in _load_cases(split)}
    summary: dict[str, Any] = {"split": split, "reps": args.reps, "generated_at": datetime.now().isoformat(timespec="seconds"),
                               "n_cases_paired": len(means), "metrics": {}, "categories": {}, "invalid_rows": invalid}
    lines = [f"# eval-v1 · old (90fc37d, 11 agentes) vs new (2ad7163, Ian + paquetes) · {split} · {OUT.name}", "",
             f"Casos: {'subconjunto de ' + str(len(IDS)) + ' ids' if IDS is not None else 'todos'}.",
             f"Generado {summary['generated_at']}. Repeticiones: {args.reps}. Preguntas emparejadas con al menos una repetición válida en ambas: **{len(means)}**.",
             f"Modelo fijo: `{PIN_MODEL}`. IC 95 % por bootstrap pareado por pregunta (10 000 remuestreos) de la diferencia new − old.",
             "Regla: si el IC incluye 0 se informa «sin diferencia».", "",
             "## Métricas globales", "", "| Métrica | n | old | new | new − old | IC 95 % | Lectura |", "|---|---|---|---|---|---|---|"]
    for k, label in METRICS:
        pairs = [(d["old"][k], d["new"][k]) for d in means.values() if k in d.get("old", {}) and k in d.get("new", {})]
        if len(pairs) < 2:
            continue
        diffs = [n - o for o, n in pairs]
        mean, lo, hi = _boot(diffs)
        verdict = "sin diferencia" if lo <= 0 <= hi else ("new mayor" if lo > 0 else "new menor")
        o_mean, n_mean = statistics.mean(p[0] for p in pairs), statistics.mean(p[1] for p in pairs)
        summary["metrics"][k] = {"n": len(pairs), "old": o_mean, "new": n_mean, "diff": mean, "ci95": [lo, hi], "verdict": verdict}
        lines.append(f"| {label} | {len(pairs)} | {_fmt(o_mean, k)} | {_fmt(n_mean, k)} | {_fmt(mean, k)} | [{_fmt(lo, k)}, {_fmt(hi, k)}] | {verdict} |")

    # Victorias del juez: por pregunta, signo de (victorias new − victorias old) en sus repeticiones.
    per_case_sign = {"new": 0, "old": 0, "empate": 0}
    raw = {"new": 0, "old": 0, "empate": 0}
    for d in means.values():
        js = d.get("_judge") or []
        for j in js:
            raw[j["winner"]] += 1
        if js:
            s = sum(1 for j in js if j["winner"] == "new") - sum(1 for j in js if j["winner"] == "old")
            per_case_sign["new" if s > 0 else "old" if s < 0 else "empate"] += 1
    n_dec = per_case_sign["new"] + per_case_sign["old"]
    p_sign = _binom_p(per_case_sign["new"], n_dec)
    # McNemar exacto sobre «reglas OK» (mayoría de repeticiones por pregunta).
    b = sum(1 for d in means.values() if d["old"]["ok"] >= 0.5 > d["new"]["ok"])
    c = sum(1 for d in means.values() if d["new"]["ok"] >= 0.5 > d["old"]["ok"])
    p_mc = _binom_p(c, b + c)
    summary["judge_wins"] = {"per_case": per_case_sign, "sign_test_p": p_sign, "raw_pairs": raw}
    summary["mcnemar_ok"] = {"old_only": b, "new_only": c, "p": p_mc}
    lines += ["", "## Victorias del juez y McNemar", "",
              f"- Por pregunta (signo de victorias en sus repeticiones): new {per_case_sign['new']} · old {per_case_sign['old']} · empate {per_case_sign['empate']}. "
              f"Test de signos exacto (sin empates): p = {p_sign:.3f}{' → sin diferencia' if not p_sign < 0.05 else ''}.",
              f"- Todos los pares pregunta×repetición: new {raw['new']} · old {raw['old']} · empate {raw['empate']}.",
              f"- Reglas OK (mayoría por pregunta), discordantes: solo old OK = {b}, solo new OK = {c}. McNemar exacto: p = {p_mc:.3f}{' → sin diferencia' if not p_mc < 0.05 else ''}."]

    # Estabilidad entre repeticiones.
    lines += ["", "## Estabilidad entre repeticiones (misma versión, misma pregunta)", ""]
    for lbl in FLEETS:
        multi = [d[lbl]["_ok_reps"] for d in means.values() if len(d[lbl]["_ok_reps"]) >= 2]
        flips = sum(1 for x in multi if len(set(x)) > 1)
        summary.setdefault("stability", {})[lbl] = {"cases_with_2plus_reps": len(multi), "ok_discordant": flips}
        if multi:
            lines.append(f"- {lbl}: {flips}/{len(multi)} preguntas ({flips / len(multi) * 100:.1f} %) cambian de OK a no-OK entre repeticiones.")
    if not any(len(d["old"]["_ok_reps"]) >= 2 for d in means.values()):
        lines.append("- Solo hay una repetición válida: no se puede medir.")

    # Taxonomía de fallos.
    tax = {lbl: dict.fromkeys(FAILURE_TYPES, 0) for lbl in FLEETS}
    for d in means.values():
        for j in d.get("_judge") or []:
            for lbl in FLEETS:
                tax[lbl][j.get(f"fallo_{lbl}") or "otro"] += 1
    summary["failure_taxonomy"] = tax
    lines += ["", "## Taxonomía de fallos (etiqueta del juez, pares pregunta×repetición)", "", "| Tipo | old | new |", "|---|---|---|"]
    lines += [f"| {t} | {tax['old'][t]} | {tax['new'][t]} |" for t in FAILURE_TYPES]

    # Por categoría.
    lines += ["", "## Por categoría", "", "Con n < 15 es solo descriptivo (sin IC).", "",
              "| Categoría | n | OK old | OK new | juez old | juez new | LLM old | LLM new | seg old | seg new | IC OK (new−old) |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for cat in sorted({cats.get(cid, "?") for cid in means}):
        ds = [d for cid, d in means.items() if cats.get(cid) == cat]

        def avg(lbl: str, k: str, ds: list = ds) -> float:
            vals = [d[lbl][k] for d in ds if k in d[lbl]]
            return statistics.mean(vals) if vals else float("nan")

        ci = "—"
        if len(ds) >= 15:
            _, lo, hi = _boot([d["new"]["ok"] - d["old"]["ok"] for d in ds])
            ci = f"[{lo * 100:.0f}, {hi * 100:.0f}] pp"
        summary["categories"][cat] = {"n": len(ds), **{f"{k}_{lbl}": avg(lbl, k) for lbl in FLEETS for k in ("ok", "judge", "llm_calls", "seconds_net")}}
        lines.append(f"| {cat} | {len(ds)} | {avg('old', 'ok') * 100:.0f} % | {avg('new', 'ok') * 100:.0f} % | {avg('old', 'judge'):.2f} | {avg('new', 'judge'):.2f} | "
                     f"{avg('old', 'llm_calls'):.1f} | {avg('new', 'llm_calls'):.1f} | {avg('old', 'seconds_net'):.1f} | {avg('new', 'seconds_net'):.1f} | {ci} |")

    # Acuerdo juez-humano.
    sheet, keyf = OUT / "human_sheet.csv", OUT / "human_key.json"
    if sheet.exists() and keyf.exists():
        key = json.loads(keyf.read_text())
        jmap = {(r["id"], r["rep"]): r for r in _rows(OUT / "judge.jsonl") if "error" not in r}
        agree = tot = 0
        hum, jud = [], []
        for r in csv.DictReader(sheet.open(encoding="utf-8")):
            h = (r.get("mejor (A/B/empate)") or "").strip().upper()
            if h not in {"A", "B", "EMPATE"}:
                continue
            k = key[r["par"]]
            hw = "empate" if h == "EMPATE" else ("new" if (h == "A") == k["new_is_a"] else "old")
            j = jmap.get((k["id"], k["rep"]))
            if not j:
                continue
            tot += 1
            agree += hw == j["winner"]
            hum.append(hw)
            jud.append(j["winner"])
        if tot:
            kappa = _kappa(hum, jud)
            summary["human_agreement"] = {"n": tot, "agree": agree, "kappa": kappa}
            lines += ["", "## Acuerdo juez–humano", "", f"- {agree}/{tot} pares con el mismo ganador ({agree / tot * 100:.0f} %), κ de Cohen = {kappa:.2f}."]
    else:
        lines += ["", "## Acuerdo juez–humano", "", "- Pendiente: Javi aún no ha rellenado `human_sheet.csv`."]

    # Filas inválidas.
    lines += ["", f"## Filas inválidas ({len(invalid)})", "", "No se puntúan. Motivos: modelo distinto del fijado, cuota diaria, error LLM tras reintentos, agy.", ""]
    if invalid:
        lines += ["| Caso | Versión | Rep | Motivo | Modelos |", "|---|---|---|---|---|"]
        lines += [f"| {r['id']} | {r['label']} | {r['rep']} | {'; '.join(r['invalid_reasons'])[:160]} | {', '.join(r['models_called'])} |" for r in invalid]
    lines += ["", "## Alcance", "",
              "- Integraciones simuladas (mismos datos para ambas versiones); las respuestas no tocan datos reales.",
              "- Juez LLM único; ver el acuerdo juez–humano antes de usar sus puntuaciones.",
              f"- Hash de los casos: `{_sha256(CASES[split])}`."]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / ("summary-holdout.json" if args.holdout else "summary.json")).write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (OUT / ("REPORT-holdout.md" if args.holdout else "REPORT.md")).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="eval-v1: comparación antes/después de la flota")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--reps", type=int, nargs="+", default=[1])
    r.add_argument("--case", action="append")
    r.add_argument("--holdout", action="store_true")
    r.add_argument("--resume", action="store_true", help="solo holdout: rehacer filas inválidas")
    r.add_argument("--old-repo")
    r.add_argument("--new-repo")
    r.add_argument("--pause", type=float, default=2.0)
    r.add_argument("--allow-dirty", action="store_true")
    r.add_argument("--max-calls", type=int, default=0, help="para tras N llamadas LLM (protege la cuota de producción)")
    j = sub.add_parser("judge")
    j.add_argument("--reps", type=int, nargs="+", default=[1])
    j.add_argument("--model", default=DEFAULT_JUDGE)
    j.add_argument("--holdout", action="store_true")
    j.add_argument("--pause", type=float, default=2.0)
    h = sub.add_parser("human-sheet")
    h.add_argument("--n", type=int, default=25)
    h.add_argument("--seed", type=int, default=2026)
    rp = sub.add_parser("report")
    rp.add_argument("--reps", type=int, nargs="+", default=[1])
    rp.add_argument("--holdout", action="store_true")
    for sp in (r, j, h, rp):
        sp.add_argument("--out", help="carpeta de resultados (por defecto results/compare-v1)")
        sp.add_argument("--ids-file", help="fichero con ids de casos (uno por línea, # comentarios)")
    args = p.parse_args()
    global OUT, IDS
    if args.out:
        OUT = Path(args.out).resolve()
    if args.ids_file:
        IDS = {x.strip() for x in Path(args.ids_file).read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")}
    return {"run": cmd_run, "judge": cmd_judge, "human-sheet": cmd_human_sheet, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
