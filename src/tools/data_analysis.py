"""Natalia (Analista de datos): datasets + sandboxed pandas/matplotlib/scikit-learn analyses.

Design (see analysis_worker.py for the child side):
- Datasets are stored as pandas pickles under ``data/datasets`` with metadata in SQLite. They come from
  inline data passed by the model (records / CSV text / columns+rows) or from files uploaded in the web
  chat (CSV, TSV, Excel, JSON).
- Every analysis runs in a short-lived child process (``python -I analysis_worker.py``) with rlimits
  (CPU, memory, file size, processes), a wall-clock timeout, an empty environment, no network and — on
  Linux as root (the Docker image) — running as ``nobody`` while the app tree (/app: .env, DB, vault,
  credentials) is mode 0700, so the analysis code cannot read any of it.
- Built-in analyses (profile, correlation, PCA, clustering, regression, time series, distribution, group
  comparison, generic charts) cover most requests without writing code. ``run_python_analysis`` lets the
  model write custom pandas/matplotlib code, validated by an AST allowlist before it is executed.
- Figures come back as PNG and are attached to the turn as image artifacts. Code is never returned to
  the chat.
"""

from __future__ import annotations

import ast
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.core.interfaces import ToolSpec, VisualArtifact

logger = logging.getLogger(__name__)

WORKER_PATH = Path(__file__).with_name("analysis_worker.py")
DATA_FILE_EXTENSIONS = {".csv", ".tsv", ".txt", ".xlsx", ".xls", ".json", ".jsonl"}
MAX_DATASET_ROWS = 300_000
MAX_DATASET_COLS = 300
MAX_INLINE_CHARS = 400_000
DEFAULT_TIMEOUT_SEC = 90
ANALYSIS_KINDS = ("profile", "correlation", "pca", "clustering", "regression", "timeseries", "distribution", "compare_groups", "chart")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS analysis_datasets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    rows INTEGER NOT NULL DEFAULT 0,
    cols INTEGER NOT NULL DEFAULT 0,
    columns_json TEXT NOT NULL DEFAULT '[]',
    session_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

# --------------------------------------------------------------------------------------------
# User-code validation (first layer; the worker's jail is the second)
# --------------------------------------------------------------------------------------------
ALLOWED_IMPORT_ROOTS = {
    "numpy", "pandas", "scipy", "sklearn", "matplotlib", "seaborn", "math", "statistics", "datetime", "itertools",
    "collections", "functools", "re", "json", "random", "string", "textwrap", "decimal", "fractions", "operator",
    "calendar", "typing", "dataclasses", "warnings", "cycler", "time",
}
BANNED_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr",
    "input", "breakpoint", "help", "exit", "quit", "memoryview", "object", "super", "classmethod", "staticmethod",
    "property", "dir",
}
BANNED_ATTRS = {
    "system", "popen", "spawn", "fork", "remove", "unlink", "rmdir", "rmtree", "chmod", "chown", "kill", "environ",
    "savefig", "imread", "imsave", "fromfile", "tofile", "memmap", "open_memmap", "loadtxt", "savetxt", "genfromtxt",
    "fromregex", "ctypeslib", "f2py", "lib", "testing", "distutils", "DataSource", "eval", "query", "urlopen",
    "get_data_home", "subprocess", "socket", "builtins", "modules", "import_module", "show_versions", "use",
    "rc_file", "rc_file_defaults", "style", "font_manager", "get_cachedir", "get_configdir", "matplotlib_fname",
}
BANNED_ATTR_PREFIXES = ("read_", "load", "save", "fetch_", "dump", "_")
ALLOWED_TO_ATTRS = {
    "to_numpy", "to_dict", "to_list", "to_frame", "to_datetime", "to_numeric", "to_timedelta", "to_period",
    "to_timestamp", "to_string", "to_records", "to_series", "to_offset", "to_pydatetime", "to_flat_index", "to_rgba",
    "to_hex", "to_rgb", "to_julian_date", "to_rgba_array",
}


class CodeRejected(ValueError):
    """User code failed static validation."""


def validate_user_code(code: str) -> None:
    """Static allowlist check for model-written analysis code. Raises CodeRejected with a clear reason."""
    if not code or not code.strip():
        raise CodeRejected("No hay código.")
    if len(code) > 20_000:
        raise CodeRejected("Código demasiado largo (máx. 20.000 caracteres).")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise CodeRejected(f"Error de sintaxis en la línea {exc.lineno}: {exc.msg}") from exc
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in ALLOWED_IMPORT_ROOTS:
                    raise CodeRejected(f"Import no permitido: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module or node.module.split(".")[0] not in ALLOWED_IMPORT_ROOTS:
                raise CodeRejected(f"Import no permitido: {node.module}")
            for alias in node.names:
                if alias.name == "*" or alias.name.startswith("_"):
                    raise CodeRejected("Import con * o de nombres privados no permitido.")
                if alias.name in BANNED_ATTRS or alias.name in BANNED_NAMES or alias.name.startswith(BANNED_ATTR_PREFIXES) or (
                    alias.name.startswith("to_") and alias.name not in ALLOWED_TO_ATTRS
                ):
                    raise CodeRejected(f"Import no permitido: {alias.name}")
        elif isinstance(node, ast.Name):
            if node.id in BANNED_NAMES or node.id.startswith("__"):
                raise CodeRejected(f"Uso no permitido: {node.id}")
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            if attr in BANNED_ATTRS:
                raise CodeRejected(f"Atributo no permitido: .{attr}")
            if attr.startswith(BANNED_ATTR_PREFIXES):
                raise CodeRejected(f"Atributo no permitido: .{attr} (sin E/S de ficheros ni atributos privados)")
            if attr.startswith("to_") and attr not in ALLOWED_TO_ATTRS:
                raise CodeRejected(f"Exportar con .{attr} no está permitido: devuelve los datos en `result`.")
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith)):
            raise CodeRejected("Construcción no permitida (global/nonlocal/async).")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "__" in node.value:
            raise CodeRejected("Cadenas con '__' no permitidas.")


_FENCE_RE = re.compile(r"```[\w+-]*\n.*?```", re.DOTALL)


def strip_code_blocks(text: str) -> str:
    """Remove fenced code blocks from a reply (the user does not want chart code in the chat)."""
    if not text or "```" not in text:
        return text
    cleaned = _FENCE_RE.sub("", text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned or "He generado el análisis; los resultados están en las gráficas."


# --------------------------------------------------------------------------------------------
# Service
# --------------------------------------------------------------------------------------------
_DEFAULT_SERVICE: "DataAnalysisService | None" = None


def default_data_analysis_service() -> "DataAnalysisService | None":
    """The app's dataset store (last one built), so other tools (e.g. the expenses sheet) can hand
    data to Natalia without extra wiring."""
    return _DEFAULT_SERVICE


class DataAnalysisService:
    def __init__(
        self,
        db: Any,
        data_dir: Path | str,
        *,
        python_executable: str | None = None,
        timeout_sec: int = DEFAULT_TIMEOUT_SEC,
        memory_limit_mb: int = 1536,
        theme: str = "dark",
    ) -> None:
        self.db = db
        self.root = Path(data_dir) / "datasets"
        self.root.mkdir(parents=True, exist_ok=True)
        self.jobs_root = Path(data_dir) / "analysis_jobs"
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        # Shared matplotlib font cache (built once; readable by the unprivileged worker).
        self.mpl_cache = Path(data_dir) / "analysis_mplcache"
        self.mpl_cache.mkdir(parents=True, exist_ok=True)
        for d in (self.jobs_root, self.mpl_cache):
            try:
                os.chmod(d, 0o755)
            except OSError:
                pass
        self.python = python_executable or sys.executable
        # Directories the unprivileged worker must not be able to enter (Linux/root only).
        self.protect_paths = [str(p) for p in dict.fromkeys(
            [Path(__file__).resolve().parents[2], Path(data_dir).resolve()]
        )]
        self._protect()
        self.timeout_sec = timeout_sec
        self.memory_limit_mb = memory_limit_mb
        self.theme = theme
        self._ensure_schema()
        global _DEFAULT_SERVICE
        _DEFAULT_SERVICE = self

    def _protect(self) -> None:
        if not sys.platform.startswith("linux") or os.geteuid() != 0:
            return
        for path in self.protect_paths:
            try:
                os.chmod(path, 0o700)
            except OSError as exc:
                logger.warning("No pude proteger %s para el worker de análisis: %s", path, exc)

    # ---------------------------------------------------------------- schema / metadata
    def _ensure_schema(self) -> None:
        self.db.ensure_schema(_SCHEMA)

    def _path(self, dataset_id: str) -> Path:
        if not re.fullmatch(r"ds_[a-f0-9]{10}", dataset_id or ""):
            raise KeyError(f"Dataset inválido: {dataset_id}")
        return self.root / f"{dataset_id}.pkl"

    def list_datasets(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT id, name, source, rows, cols, columns_json, created_at FROM analysis_datasets "
                "ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [self._row_to_meta(r) for r in rows]

    def get_dataset(self, dataset_id: str) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id, name, source, rows, cols, columns_json, created_at FROM analysis_datasets WHERE id = ?",
                (dataset_id,),
            ).fetchone()
        return self._row_to_meta(row) if row else None

    def resolve(self, ref: str) -> dict[str, Any]:
        """Find a dataset by id or (case-insensitive) name; most recent wins."""
        ref = (ref or "").strip()
        meta = self.get_dataset(ref) if ref.startswith("ds_") else None
        if meta is None and ref:
            for m in self.list_datasets(200):
                if m["name"].lower() == ref.lower():
                    meta = m
                    break
        if meta is None:
            raise KeyError(f"No encuentro el dataset «{ref}». Usa `list_datasets` o carga datos con `load_dataset`.")
        return meta

    def delete_dataset(self, dataset_id: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM analysis_datasets WHERE id = ?", (dataset_id,))
        try:
            self._path(dataset_id).unlink(missing_ok=True)
        except KeyError:
            pass
        return bool(getattr(cur, "rowcount", 0))

    @staticmethod
    def _row_to_meta(row: Any) -> dict[str, Any]:
        r = dict(row) if not isinstance(row, (tuple, list)) else dict(
            zip(["id", "name", "source", "rows", "cols", "columns_json", "created_at"], row)
        )
        r["columns"] = json.loads(r.pop("columns_json") or "[]")
        return r

    # ---------------------------------------------------------------- ingestion
    def _store(self, df: Any, *, name: str, source: str, session_id: str = "") -> dict[str, Any]:
        import pandas as pd

        if df is None or df.empty:
            raise ValueError("El dataset está vacío.")
        if len(df) > MAX_DATASET_ROWS or df.shape[1] > MAX_DATASET_COLS:
            raise ValueError(f"Dataset demasiado grande (máx. {MAX_DATASET_ROWS} filas y {MAX_DATASET_COLS} columnas).")
        df = df.copy()
        df.columns = [str(c).strip() or f"col_{i}" for i, c in enumerate(df.columns)]
        df = df.loc[:, ~pd.Index(df.columns).duplicated()]
        for col in df.columns:
            s = df[col]
            if s.dtype == object or pd.api.types.is_string_dtype(s):
                num = pd.to_numeric(s.astype(str).str.replace(",", ".", regex=False).str.replace(r"[€$%\s]", "", regex=True), errors="coerce")
                if s.notna().sum() and num.notna().sum() >= 0.9 * s.notna().sum():
                    df[col] = num
                    continue
                if re.search(r"fecha|date|día|dia|time|hora|mes|month", col, re.IGNORECASE) or s.astype(str).str.match(
                    r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}"
                ).mean() > 0.8:
                    dt = pd.to_datetime(s, errors="coerce", dayfirst=not s.astype(str).str.match(r"^\d{4}-").all())
                    if dt.notna().sum() >= 0.8 * s.notna().sum():
                        df[col] = dt
        dataset_id = f"ds_{uuid.uuid4().hex[:10]}"
        df.to_pickle(self._path(dataset_id))
        columns = [{"name": str(c), "dtype": str(t)} for c, t in df.dtypes.items()]
        now = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO analysis_datasets (id, name, source, rows, cols, columns_json, session_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (dataset_id, name[:120] or dataset_id, source[:200], int(len(df)), int(df.shape[1]), json.dumps(columns), session_id, now),
            )
        meta = self.get_dataset(dataset_id) or {}
        meta["preview"] = df.head(5).astype(str).values.tolist()
        return meta

    def create_from_inline(
        self,
        *,
        name: str,
        records: list[dict[str, Any]] | None = None,
        csv_text: str = "",
        columns: list[str] | None = None,
        rows: list[list[Any]] | None = None,
        session_id: str = "",
    ) -> dict[str, Any]:
        import pandas as pd

        if records:
            df = pd.DataFrame.from_records(records)
        elif columns and rows:
            df = pd.DataFrame(rows, columns=columns)
        elif csv_text and csv_text.strip():
            if len(csv_text) > MAX_INLINE_CHARS:
                raise ValueError("CSV inline demasiado largo; súbelo como archivo en el chat.")
            sample = csv_text[:2000]
            sep = ";" if sample.count(";") > sample.count(",") else ("\t" if "\t" in sample else ",")
            df = pd.read_csv(io.StringIO(csv_text.strip()), sep=sep)
        else:
            raise ValueError("Pasa `records`, `columns`+`rows` o `csv_text`.")
        return self._store(df, name=name or "datos", source="inline", session_id=session_id)

    def create_from_file(self, raw: bytes, filename: str, *, name: str = "", session_id: str = "") -> dict[str, Any]:
        import pandas as pd

        ext = Path(filename or "").suffix.lower()
        bio = io.BytesIO(raw)
        if ext in {".xlsx", ".xls"}:
            df = pd.read_excel(bio)
        elif ext in {".json", ".jsonl"}:
            text = raw.decode("utf-8", errors="replace")
            df = pd.read_json(io.StringIO(text), lines=ext == ".jsonl" or text.lstrip().startswith("{") and "\n{" in text)
        else:
            text = raw.decode("utf-8-sig", errors="replace")
            sample = text[:4000]
            sep = "\t" if ext == ".tsv" or sample.count("\t") > sample.count(",") else (";" if sample.count(";") > sample.count(",") else ",")
            df = pd.read_csv(io.StringIO(text), sep=sep)
        return self._store(df, name=name or Path(filename).stem or "datos", source=f"archivo:{filename}", session_id=session_id)

    # ---------------------------------------------------------------- execution
    def _limits(self) -> Any:
        if not sys.platform.startswith("linux") and sys.platform != "darwin":
            return None
        mem = self.memory_limit_mb * 1024 * 1024
        cpu = self.timeout_sec

        def _apply() -> None:  # runs in the child between fork and exec
            import resource

            os.setsid()
            for lim, val in (
                (resource.RLIMIT_CPU, (cpu, cpu + 5)),
                (resource.RLIMIT_FSIZE, (50 * 1024 * 1024, 50 * 1024 * 1024)),
                (resource.RLIMIT_NOFILE, (256, 256)),
                (resource.RLIMIT_CORE, (0, 0)),
            ):
                try:
                    resource.setrlimit(lim, val)
                except (ValueError, OSError):
                    pass
            if sys.platform.startswith("linux"):
                try:
                    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
                except (ValueError, OSError):
                    pass

        return _apply

    def _run_job(self, job: dict[str, Any], dataset_ids: dict[str, str]) -> dict[str, Any]:
        job_dir = Path(tempfile.mkdtemp(prefix="job_", dir=self.jobs_root))
        try:
            os.chmod(job_dir, 0o755)
            job["datasets"] = {alias: str(self._path(ds_id)) for alias, ds_id in dataset_ids.items()}
            job["job_dir"] = str(job_dir)
            job["protect"] = self.protect_paths
            job.setdefault("theme", self.theme)
            env = {
                "PATH": "/usr/bin:/bin",
                "HOME": str(job_dir),
                "MPLCONFIGDIR": str(job_dir / ".mpl"),
                "MPLBACKEND": "Agg",
                "OMP_NUM_THREADS": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1",
                "PYTHONHASHSEED": "0",
                "LANG": "C.UTF-8",
            }
            env["MPLCONFIGDIR"] = os.environ.get("ANALYSIS_MPL_CACHE") or str(self.mpl_cache)
            started = time.monotonic()
            proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [self.python, "-I", "-B", str(WORKER_PATH)],
                input=json.dumps(job),
                capture_output=True,
                text=True,
                timeout=self.timeout_sec + 15,
                env=env,
                cwd=str(job_dir),
                preexec_fn=self._limits(),  # noqa: PLW1509
            )
            elapsed = round(time.monotonic() - started, 2)
            try:
                payload = json.loads(proc.stdout or "{}")
            except json.JSONDecodeError:
                payload = {"ok": False, "error": (proc.stderr or "")[-800:] or f"Proceso terminó con código {proc.returncode}"}
            if proc.returncode and not payload.get("ok"):
                reason = {-24: "superó el límite de CPU", -9: "fue detenido (memoria o tiempo)", -11: "falló (segfault)"}.get(
                    proc.returncode, f"terminó con código {proc.returncode}"
                )
                if not payload.get("error") or payload["error"].startswith("Proceso terminó"):
                    payload = {"ok": False, "error": f"El análisis {reason}. Simplifica el cálculo o muestrea los datos."}
            payload["elapsed_sec"] = elapsed
            return payload
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"El análisis superó el tiempo máximo ({self.timeout_sec}s). Simplifica o muestrea los datos."}
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)

    def _attach(self, figures: list[dict[str, str]], summary: str) -> list[str]:
        try:
            from src.tools.graphics import current_artifacts_var

            bucket = current_artifacts_var.get()
        except Exception:
            bucket = None
        ids: list[str] = []
        for fig in figures:
            artifact_id = f"ana_{uuid.uuid4().hex[:10]}"
            ids.append(artifact_id)
            if bucket is None:
                continue
            bucket.append(
                VisualArtifact(
                    artifact_id=artifact_id,
                    title=fig.get("title") or "Gráfica",
                    kind="image",
                    summary=summary[:300],
                    html="",
                    svg="",
                    png_b64=fig.get("png_b64"),
                    spec={"agent": "graphics", "type": "analysis_figure"},
                )
            )
        return ids

    def _attach_report(self, report: dict[str, Any], figures: list[dict[str, str]], *, summary: str, subtitle: str) -> str:
        try:
            from src.tools.graphics import current_artifacts_var

            bucket = current_artifacts_var.get()
        except Exception:
            bucket = None
        artifact_id = f"ana_{uuid.uuid4().hex[:10]}"
        title = report.get("label") or (report.get("charts") or [{}])[0].get("title") or "Análisis"
        payload = dict(report)
        if not payload.get("subtitle"):
            payload["subtitle"] = subtitle
        pngs = [f.get("png_b64") for f in figures if f.get("png_b64")]
        if len(pngs) > 1:
            payload["telegram_pngs"] = pngs[1:]  # stripped before reaching the web (see core.artifacts)
        if bucket is not None:
            bucket.append(
                VisualArtifact(
                    artifact_id=artifact_id,
                    title=title,
                    kind="analysis",
                    summary=summary[:300],
                    html="",
                    svg="",
                    png_b64=pngs[0] if pngs else None,
                    spec={"id": artifact_id, "type": "analysis", "title": title, "subtitle": payload.get("subtitle") or None,
                          "agent": "graphics", "payload": payload},
                )
            )
        return artifact_id

    def _finish(self, payload: dict[str, Any], *, summary: str, builtin: bool = True, subtitle: str = "") -> dict[str, Any]:
        if not payload.get("ok"):
            out = {"status": "error", "error": payload.get("error", "Error desconocido")}
            if payload.get("where"):
                out["where"] = payload["where"]
            if payload.get("stdout"):
                out["stdout"] = payload["stdout"][-2000:]
            return out
        figures = payload.get("figures") or []
        report = payload.get("report")
        titles: list[str] = []
        if report:
            # One native card (ECharts in the app theme). Builtin matplotlib PNGs only travel for Telegram;
            # figures drawn by custom code are still shown as images.
            self._attach_report(report, figures if builtin else [], summary=summary, subtitle=subtitle)
            titles = [c.get("title") for c in report.get("charts", [])]
            if not builtin and figures:
                self._attach(figures, summary)
                titles += [f.get("title") for f in figures]
        elif figures:
            self._attach(figures, summary)
            titles = [f.get("title") for f in figures]
        return {
            "status": "ok",
            "result": payload.get("result"),
            "stdout": payload.get("stdout", "")[-4000:] or None,
            "charts_created": len(titles),
            "chart_titles": titles,
            "nota": "Las gráficas ya están en el chat. No pegues código ni base64 en tu respuesta.",
        }

    def analyze(self, dataset: str, analysis: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        meta = self.resolve(dataset)
        analysis = (analysis or "").strip().lower()
        if analysis not in ANALYSIS_KINDS:
            return {"status": "error", "error": f"Análisis desconocido «{analysis}». Opciones: {', '.join(ANALYSIS_KINDS)}"}
        payload = self._run_job({"mode": "builtin", "analysis": analysis, "params": params or {}}, {"df": meta["id"]})
        return self._finish(payload, summary=f"{analysis} · {meta['name']}", builtin=True, subtitle=meta["name"])

    def run_code(self, code: str, datasets: list[str] | None = None, goal: str = "") -> dict[str, Any]:
        try:
            validate_user_code(code)
        except CodeRejected as exc:
            return {"status": "rejected", "error": str(exc)}
        ids: dict[str, str] = {}
        for ref in datasets or []:
            meta = self.resolve(ref)
            alias = re.sub(r"\W+", "_", meta["name"].lower()).strip("_") or meta["id"]
            ids[alias if alias not in ids else meta["id"]] = meta["id"]
        payload = self._run_job({"mode": "code", "code": code}, ids)
        return self._finish(payload, summary=goal or "Análisis personalizado", builtin=False, subtitle=goal or "")

    # ---------------------------------------------------------------- tools
    def build_tools(self) -> list[ToolSpec]:
        svc = self

        def load_dataset(
            name: str,
            records: list[dict[str, Any]] | None = None,
            csv_text: str = "",
            columns: list[str] | None = None,
            rows: list[list[Any]] | None = None,
        ) -> dict[str, Any]:
            try:
                from src.tools.calendar_api import current_session_var

                session_id = current_session_var.get() or ""
            except Exception:
                session_id = ""
            try:
                meta = svc.create_from_inline(
                    name=name, records=records, csv_text=csv_text, columns=columns, rows=rows, session_id=str(session_id)
                )
            except Exception as exc:
                return {"status": "error", "error": str(exc)[:500]}
            return {"status": "ok", "dataset": meta}

        def list_datasets() -> dict[str, Any]:
            datasets = svc.list_datasets()
            out: dict[str, Any] = {"datasets": datasets}
            if any(str(d.get("name", "")).lower() == "gastos_transacciones" for d in datasets):
                out["nota"] = (
                    "«gastos_transacciones» tiene TODOS los movimientos de la hoja de gastos (una fila por gasto): "
                    "úsalo para cualquier análisis de gastos; no pidas un CSV."
                )
            return out

        def analyze_data(
            dataset: str, analysis: str, params: dict[str, Any] | None = None, **extra: Any
        ) -> dict[str, Any]:
            # Models sometimes put analysis params at the top level: fold them into `params`.
            merged = {**{k: v for k, v in extra.items() if v is not None}, **(params or {})}
            try:
                return svc.analyze(dataset, analysis, merged)
            except KeyError as exc:
                return {"status": "error", "error": str(exc)}

        def run_python_analysis(code: str, datasets: list[str] | None = None, goal: str = "") -> dict[str, Any]:
            try:
                return svc.run_code(code, datasets, goal)
            except KeyError as exc:
                return {"status": "error", "error": str(exc)}

        return [
            ToolSpec(
                name="load_dataset",
                description=(
                    "Guarda datos tabulares para analizarlos (devuelve `dataset.id`, columnas y tipos). Pasa los datos "
                    "reales que te den: `records` (lista de objetos), `columns`+`rows`, o `csv_text`. Los archivos que el "
                    "usuario sube al chat ya llegan cargados con su id."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Nombre corto del dataset (ej. 'gastos_2026')."},
                        "records": {"type": "array", "items": {"type": "object"}, "description": "Filas como objetos {columna: valor}."},
                        "columns": {"type": "array", "items": {"type": "string"}},
                        "rows": {"type": "array", "items": {"type": "array", "items": {}}},
                        "csv_text": {"type": "string", "description": "CSV con cabecera (separador , ; o tab)."},
                    },
                    "required": ["name"],
                },
                func=load_dataset,
            ),
            ToolSpec(
                name="list_datasets",
                description="Lista los datasets disponibles (id, nombre, filas, columnas y tipos).",
                parameters={"type": "object", "properties": {}},
                func=list_datasets,
            ),
            ToolSpec(
                name="analyze_data",
                description=(
                    "Ejecuta un análisis estadístico predefinido con pandas/scipy/scikit-learn y genera gráficas "
                    "matplotlib/seaborn en el chat. `analysis` y sus `params`:\n"
                    "- profile: resumen, tipos, nulos, distribuciones. {}\n"
                    "- correlation: matriz + pares más correlacionados con p-valor. {method: pearson|spearman|kendall, columns?, target?}\n"
                    "- pca: varianza explicada + biplot. {columns?, n_components?, color_by?, standardize?}\n"
                    "- clustering: k-means con k óptimo por silhouette + perfiles. {columns?, k?}\n"
                    "- regression: OLS con p-valores, R², pesos estandarizados + random forest. {target, features?}\n"
                    "- timeseries: remuestreo, media móvil, tendencia, anomalías, estacionalidad. {date_column?, value_columns?, freq?: D|W|M|Q|Y, agg?: sum|mean|..., window?}\n"
                    "- distribution: histograma+KDE, normalidad, outliers, boxplot por grupo. {columns?, group_by?}\n"
                    "- compare_groups: medias/medianas por grupo + t-test/Mann-Whitney o ANOVA/Kruskal. {value_column, group_column}\n"
                    "- chart: gráfica genérica. {kind: line|bar|barh|scatter|hist|box|violin|area|pie|pairplot, x, y (str o lista), hue?, agg?: sum|mean|count, top_n?, title, xlabel?, ylabel?, x_is_date?}. "
                    "Mapa de calor: {kind: heatmap, x: columnas, y: filas, value: columna numérica, agg: mean|sum}. "
                    "Partes de fecha se crean solas si las nombras en x/y/hue: mes, dia_semana, semana, año, trimestre, dia, hora (usa `date_column` si hay varias fechas)."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "dataset": {"type": "string", "description": "Id (ds_...) o nombre del dataset."},
                        "analysis": {"type": "string", "enum": list(ANALYSIS_KINDS)},
                        "params": {"type": "object", "description": "Parámetros del análisis (ver descripción)."},
                    },
                    "required": ["dataset", "analysis"],
                },
                func=analyze_data,
            ),
            ToolSpec(
                name="run_python_analysis",
                description=(
                    "Ejecuta código Python propio en un entorno aislado (sin red ni ficheros) para análisis o gráficas que "
                    "no cubre `analyze_data`. Variables disponibles: `df` (primer dataset), `dfs` (dict nombre→DataFrame), "
                    "`pd`, `np`, `plt`, `sns`, `stats` (scipy.stats), `PALETTE` (colores de la flota, en orden). PREFERIDO para "
                    "que se vea nativo en la app: `echart(option_dict, 'título')` (opción ECharts: xAxis/yAxis/series; sin colores, "
                    "los pone el tema), `kpi('etiqueta', valor, 'unidad')`, `table('título', dataframe)`, `note('texto')`. Puedes "
                    "importar numpy, pandas, scipy, sklearn, matplotlib, seaborn, math, statistics, datetime, collections... "
                    "Guarda los números clave en el dict `result` (se te devuelve) y usa `print` con moderación. Cada "
                    "figura de matplotlib abierta se convierte en imagen para el chat (o llama a `show('título')`). "
                    "Prohibido: leer/escribir ficheros, red, os/sys, atributos privados. El código NUNCA se muestra al usuario."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "code": {"type": "string", "description": "Código Python."},
                        "datasets": {"type": "array", "items": {"type": "string"}, "description": "Ids o nombres de datasets a cargar."},
                        "goal": {"type": "string", "description": "Qué pretende el análisis (una frase)."},
                    },
                    "required": ["code"],
                },
                func=run_python_analysis,
            ),
        ]


def dataset_prompt(meta: dict[str, Any], original_name: str, caption: str = "") -> str:
    """Chat message that hands an uploaded dataset to Natalia through the orchestrator."""
    cols = ", ".join(f"{c['name']} ({c['dtype']})" for c in meta.get("columns", [])[:40])
    request_text = (caption or "").strip() or (
        "Haz un primer análisis exploratorio: qué contiene, calidad de los datos, patrones y correlaciones "
        "relevantes, con las gráficas más útiles."
    )
    return (
        f"[Dataset subido: «{original_name}» → id {meta['id']} · {meta['rows']} filas × {meta['cols']} columnas: {cols}]\n"
        f"Natalia, analiza este dataset ({meta['id']}). {request_text}"
    )


def is_data_file(filename: str, mime_type: str = "") -> bool:
    ext = Path(filename or "").suffix.lower()
    if ext in DATA_FILE_EXTENSIONS - {".txt"}:
        return True
    return mime_type in {
        "text/csv",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "text/tab-separated-values",
    }


__all__ = [
    "ANALYSIS_KINDS",
    "CodeRejected",
    "DataAnalysisService",
    "dataset_prompt",
    "is_data_file",
    "strip_code_blocks",
    "validate_user_code",
]

