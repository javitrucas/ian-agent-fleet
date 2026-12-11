"""Natalia (Analista de datos): datasets, sandboxed analyses, code validation and wiring."""

from __future__ import annotations

import json

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.core.database import Database
from src.tools.data_analysis import (
    CodeRejected,
    DataAnalysisService,
    dataset_prompt,
    is_data_file,
    strip_code_blocks,
    validate_user_code,
)
from src.tools.graphics import current_artifacts_var


@pytest.fixture()
def svc(tmp_path: Path) -> DataAnalysisService:
    return DataAnalysisService(Database(tmp_path / "t.db"), tmp_path / "data")


def _sample_csv(n: int = 120) -> str:
    rng = np.random.default_rng(3)
    df = pd.DataFrame(
        {
            "fecha": pd.date_range("2026-01-01", periods=n, freq="D").strftime("%d/%m/%Y"),
            "pasos": rng.normal(9000, 1500, n).round(),
            "categoria": rng.choice(["ocio", "casa", "viaje"], n),
        }
    )
    df["gasto"] = (df["pasos"] * 0.003 + rng.normal(10, 3, n)).round(2)
    return df.to_csv(index=False, sep=";", decimal=",")


def test_ingestion_infers_numbers_and_dates(svc: DataAnalysisService) -> None:
    meta = svc.create_from_inline(name="Salud", csv_text=_sample_csv())
    types = {c["name"]: c["dtype"] for c in meta["columns"]}
    assert meta["rows"] == 120 and meta["cols"] == 4
    assert types["pasos"].startswith("float") and types["gasto"].startswith("float")
    assert types["fecha"].startswith("datetime64")
    assert svc.resolve("salud")["id"] == meta["id"]
    assert svc.list_datasets()[0]["id"] == meta["id"]
    with pytest.raises(KeyError):
        svc.resolve("no-existe")


def test_builtin_analysis_produces_figures_and_numbers(svc: DataAnalysisService) -> None:
    meta = svc.create_from_inline(name="salud", csv_text=_sample_csv())
    bucket: list = []
    token = current_artifacts_var.set(bucket)
    try:
        res = svc.analyze(meta["id"], "correlation", {"method": "spearman"})
    finally:
        current_artifacts_var.reset(token)
    assert res["status"] == "ok", res
    top = res["result"]["top_pairs"][0]
    assert {top["a"], top["b"]} == {"pasos", "gasto"} and top["r"] > 0.5
    assert res["charts_created"] >= 1
    # One native card (ECharts + KPIs in the app theme), not a pile of matplotlib PNGs.
    assert len(bucket) == 1
    art = bucket[0]
    assert art.kind == "analysis" and not art.html and art.spec["agent"] == "graphics"
    assert art.spec["type"] == "analysis"
    payload = art.spec["payload"]
    assert len(payload["charts"]) == res["charts_created"]
    assert all("series" in c["option"] for c in payload["charts"])
    assert payload["kpis"]
    # Theme tokens, never hard-coded colours: the browser resolves them for light/dark.
    assert "$diverging" in json.dumps(payload) or "$c0" in json.dumps(payload)
    # PNG fallback still produced for Telegram.
    assert art.png_b64
    assert "```" not in str(res)


def test_public_artifact_dict_strips_telegram_fallbacks(svc: DataAnalysisService) -> None:
    from src.core.artifacts import public_artifact_dict

    meta = svc.create_from_inline(name="salud", csv_text=_sample_csv())
    bucket: list = []
    token = current_artifacts_var.set(bucket)
    try:
        assert svc.analyze(meta["id"], "distribution", {"column": "gasto"})["status"] == "ok"
    finally:
        current_artifacts_var.reset(token)
    pub = public_artifact_dict(bucket[0])
    assert pub["png_b64"] is None
    assert "telegram_pngs" not in pub["spec"]["payload"]
    assert pub["spec"]["payload"]["charts"]
    json.dumps(pub)  # serialisable for the web API / chat history


def test_custom_code_can_build_native_report(svc: DataAnalysisService) -> None:
    meta = svc.create_from_inline(name="gastos", csv_text=_sample_csv())
    code = (
        "m = df.groupby('categoria')['gasto'].mean().round(2)\n"
        "kpi('Categorías', len(m))\n"
        "echart({'xAxis': {'type': 'category', 'data': list(m.index)}, 'yAxis': {'type': 'value'},"
        " 'series': [{'type': 'bar', 'data': list(m.values), 'itemStyle': {'color': '$c0'}}]}, title='Gasto medio')\n"
        "table('Medias', m.reset_index())\n"
        "note('Medias por categoría')\n"
    )
    bucket: list = []
    token = current_artifacts_var.set(bucket)
    try:
        res = svc.run_code(code, [meta["id"]])
    finally:
        current_artifacts_var.reset(token)
    assert res["status"] == "ok", res
    assert len(bucket) == 1 and bucket[0].kind == "analysis"
    p = bucket[0].spec["payload"]
    assert p["kpis"][0]["label"] == "Categorías"
    assert p["charts"][0]["title"] == "Gasto medio"
    assert p["tables"][0]["rows"] and p["notes"] == ["Medias por categoría"]


def test_unknown_analysis_and_bad_params_are_reported(svc: DataAnalysisService) -> None:
    meta = svc.create_from_inline(name="x", records=[{"a": 1, "b": 2}, {"a": 2, "b": 4}, {"a": 3, "b": 7}])
    assert svc.analyze(meta["id"], "magia")["status"] == "error"
    res = svc.analyze(meta["id"], "regression", {"target": "nope"})
    assert res["status"] == "error" and "nope" in res["error"]


def test_custom_code_runs_and_returns_result(svc: DataAnalysisService) -> None:
    meta = svc.create_from_inline(name="gastos", csv_text=_sample_csv())
    code = (
        "m = df.groupby('categoria')['gasto'].mean().round(2)\n"
        "result['medias'] = m\n"
        "fig, ax = plt.subplots()\n"
        "ax.bar(m.index, m.values, color=PALETTE[0])\n"
        "ax.set_title('Gasto medio por categoría')\n"
    )
    res = svc.run_code(code, [meta["id"]], goal="medias")
    assert res["status"] == "ok", res
    assert set(res["result"]["medias"]) == {"ocio", "casa", "viaje"}
    assert res["chart_titles"] == ["Gasto medio por categoría"]


def test_runtime_errors_point_to_line(svc: DataAnalysisService) -> None:
    res = svc.run_code("x = 1\ny = df['no_existe']\n", [svc.create_from_inline(name="d", records=[{"a": 1}])["id"]])
    assert res["status"] == "error" and res.get("where") == "línea 2"


@pytest.mark.parametrize(
    "code",
    [
        "import os",
        "import subprocess",
        "from os import path",
        "import socket",
        "open('/app/.env').read()",
        "pd.read_csv('/app/.env')",
        "df.to_csv('/tmp/x')",
        "df.to_pickle('/tmp/x')",
        "np.load('x.npy')",
        "plt.savefig('/tmp/x.png')",
        "().__class__.__bases__",
        "getattr(df, 'x')",
        "eval('1+1')",
        "exec('x=1')",
        "__import__('os')",
        "x = '__globals__'",
        "df.query('a > 1')",
        "np.lib.format.open_memmap('x')",
        "def f():\n    global df",
        "from sklearn.datasets import fetch_openml",
    ],
)
def test_validator_rejects_dangerous_code(code: str) -> None:
    with pytest.raises(CodeRejected):
        validate_user_code(code)


def test_validator_allows_normal_analysis_code() -> None:
    validate_user_code(
        "import numpy as np\nfrom sklearn.decomposition import PCA\nfrom scipy import stats\n"
        "x = df.select_dtypes('number').to_numpy()\nr = stats.pearsonr(x[:, 0], x[:, 1])\n"
        "result['r'] = float(r.statistic)\nd = pd.to_datetime(df['fecha'])\nprint(df.describe())\n"
    )


def test_sandbox_has_no_network(svc: DataAnalysisService) -> None:
    # Bypass the static validator to check the runtime layer on its own.
    code = (
        "try:\n    pd.read_csv('http://1.1.1.1/x.csv')\n    result['net'] = 'abierta'\n"
        "except Exception as e:\n    result['net'] = str(e)\n"
    )
    payload = svc._run_job({"mode": "code", "code": code}, {})
    assert payload["ok"] and "Red desactivada" in payload["result"]["net"]


def test_strip_code_blocks() -> None:
    text = "**Hallazgo**: suben los gastos.\n\n```python\nimport pandas as pd\n```\n\n- r = 0,8"
    out = strip_code_blocks(text)
    assert "import" not in out and "```" not in out and "r = 0,8" in out
    assert strip_code_blocks("sin código") == "sin código"


def test_is_data_file_and_prompt() -> None:
    assert is_data_file("gastos.csv") and is_data_file("x.XLSX") and is_data_file("d.json")
    assert not is_data_file("foto.png") and not is_data_file("notas.txt")
    msg = dataset_prompt({"id": "ds_0123456789", "rows": 3, "cols": 2, "columns": [{"name": "a", "dtype": "int64"}]}, "a.csv")
    assert "ds_0123456789" in msg and "Natalia" in msg


def test_analyst_agent_wiring(tmp_path: Path) -> None:
    from src.factory import build_app_container
    from src.core.fast_router import FastPathRouter
    from tests.test_web_api import _make_settings

    container = build_app_container(_make_settings(tmp_path))
    try:
        assert container.data_analysis_service is not None
        agent = container.orchestrator.specialists["graphics"]
        names = {t.name for t in agent.tools}
        assert {"load_dataset", "analyze_data", "run_python_analysis", "create_visual_artifact"} <= names
        assert agent.reply_postprocessor("hola\n```python\nx=1\n```") == "hola"
        assert "Analista de datos" in container.orchestrator._build_orchestrator_prompt("hola")
    finally:
        if container.browser_service is not None:
            container.browser_service.shutdown()
        container.engineering_service.shutdown()
        container.db.close()
    router = FastPathRouter()
    assert router.classify_deterministic("hazme un PCA de este dataset").target_agent == "graphics"
    assert router.classify_deterministic("busca correlaciones en mis datos").target_agent == "graphics"


def test_web_upload_of_csv_creates_dataset_and_routes_to_natalia(tmp_path: Path) -> None:
    from src.factory import build_app_container
    from src.interfaces.web_api import create_web_app
    from tests.test_web_api import _make_settings

    container = build_app_container(_make_settings(tmp_path))
    seen: dict[str, str] = {}

    def fake_handle(session_id: str, text: str, on_event=None):  # noqa: ANN001
        seen["text"] = text
        return SimpleNamespace(
            reply="ok", agents_used=["orchestrator", "graphics"], pending_confirmations=[], visual_artifacts=[]
        )

    container.orchestrator.handle_user_message = fake_handle  # type: ignore[method-assign]
    try:
        with TestClient(create_web_app(container)) as client:
            res = client.post(
                "/api/chat/upload",
                files={"file": ("gastos.csv", _sample_csv(30).encode(), "text/csv")},
                data={"caption": "¿qué se correlaciona con el gasto?"},
            )
            assert res.status_code == 200, res.text[:300]
            body = res.json()
            assert body["kind"] == "dataset" and body["primary_agent"] == "graphics"
            assert "ds_" in seen["text"] and "correlaciona" in seen["text"]
            bad = client.post("/api/chat/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
            assert bad.status_code == 400
    finally:
        if container.browser_service is not None:
            container.browser_service.shutdown()
        container.engineering_service.shutdown()
        container.db.close()


def test_heatmap_derives_month_and_weekday(svc: DataAnalysisService) -> None:
    meta = svc.create_from_inline(name="hm", csv_text=_sample_csv(200))
    res = svc.analyze(
        meta["id"], "chart", {"kind": "heatmap", "x": "dia_semana", "y": "mes", "value": "gasto", "agg": "mean", "title": "Gasto"}
    )
    assert res["status"] == "ok", res
    assert res["charts_created"] == 1
    missing = svc.analyze(meta["id"], "chart", {"kind": "bar", "x": "categoria"})
    assert missing["status"] == "error" and "necesita" in missing["error"]


def test_internal_lazy_imports_work_in_user_code(svc: DataAnalysisService) -> None:
    meta = svc.create_from_inline(name="d2", csv_text=_sample_csv(20))
    code = "result['fechas'] = [d.strftime('%Y-%m-%d') for d in pd.to_datetime(df['fecha']).head(2)]\n"
    res = svc.run_code(code, [meta["id"]])
    assert res["status"] == "ok", res
    assert res["result"]["fechas"][0] == "2026-01-01"


def test_near_miss_columns_and_top_level_params(svc: DataAnalysisService) -> None:
    meta = svc.create_from_inline(name="nm", csv_text=_sample_csv(60))
    tools = {t.name: t for t in svc.build_tools()}
    res = tools["analyze_data"].func(dataset="nm", analysis="timeseries", value_columns=["gast"], date_column="fecha")
    assert res["status"] == "ok", res
    assert res["result"]["columnas_interpretadas"] == {"gast": "gasto"}
    assert meta["id"].startswith("ds_")
