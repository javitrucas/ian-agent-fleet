"""Pantalla de la llamada: paneles, cámara con consentimiento, visión y vista en directo del navegador."""

import asyncio
import base64
import io
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from src.core import vision_look
from src.interfaces import live_stage
from src.interfaces.live_stage import LiveStage, StageHub, consent_from, install_live_stage, normalize_image


def picture(size=(80, 60), fmt="JPEG", **kwargs) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, fmt, **kwargs)
    return out.getvalue()


def make_stage():
    sent: list[dict] = []

    async def send(event):
        sent.append(event)

    container = SimpleNamespace(settings=SimpleNamespace(), orchestrator=SimpleNamespace(llm_client=None))
    return LiveStage(container, StageHub(), send), sent


@pytest.mark.parametrize("text,expected", [
    ("Sí, ábrela", True), ("vale", True), ("Claro, adelante", True),
    ("no", False), ("sí… bueno, no", False), ("claro que no", False), ("mejor luego", False),
    ("¿qué hora es?", None), ("necesito pensarlo", None),
])
def test_consent(text, expected):
    assert consent_from(text) is expected


def test_images_are_reencoded_without_metadata_and_non_images_rejected():
    exif = Image.Exif()
    exif[0x010E] = "calle secreta 7"
    clean = normalize_image(picture((4000, 1000), exif=exif))
    with Image.open(io.BytesIO(clean)) as img:
        assert img.format == "JPEG" and max(img.size) == 1600 and not img.getexif()
    with pytest.raises(Exception):
        normalize_image(b"<svg onload=alert(1)>")


def test_download_refuses_internal_addresses():
    with pytest.raises(ValueError):
        live_stage._download_image("http://127.0.0.1:8000/api/health")


def test_search_shows_numbered_panels_and_controls_them(monkeypatch):
    monkeypatch.setattr(live_stage, "_find_images", lambda q, n: [
        {"title": f"Foto {i}", "image": f"https://e.invalid/{i}", "url": "javascript:alert(1)" if i == 0 else "https://e.invalid"} for i in range(n)
    ])
    monkeypatch.setattr(live_stage, "_download_image", lambda url: picture())

    async def scenario():
        stage, sent = make_stage()
        result, aloud = await stage.handle("buscar_imagenes", {"consulta": "gatos", "cantidad": 2})
        assert aloud and result["nuevos"] == [1, 2] and len(result["paneles"]) == 2
        assert not any("javascript" in json.dumps(e) for e in sent)
        result, aloud = await stage.handle("controlar_pantalla", {"accion": "ampliar", "panel": 1})
        assert not aloud and sent[-1] == {"event": "stage", "op": "ampliar", "n": 1}
        # Sin número: el ampliado
        await stage.handle("controlar_pantalla", {"accion": "filtro", "filtro": "nitidez"})
        assert sent[-1]["n"] == 1
        result, aloud = await stage.handle("controlar_pantalla", {"accion": "cerrar", "panel": 9})
        assert aloud and "no está" in result["estado"]
        await stage.handle("controlar_pantalla", {"accion": "cerrar", "panel": 1})
        assert [p["panel"] for p in stage.describe()] == [2]
    asyncio.run(scenario())


def test_chart_is_read_from_its_data_not_from_pixels():
    async def scenario():
        stage, sent = make_stage()
        chart = {"artifact_id": "a", "title": "Gastos", "kind": "chart", "spec": {"type": "chart", "payload": {"option": {"v": [42]}}}}
        await stage.show_artifact(chart)
        await stage.show_artifact(chart)
        assert len([e for e in sent if e["event"] == "panel"]) == 1
        result, _ = await stage.handle("mirar_imagen", {"pregunta": "¿cuánto?"})
        assert "42" in result["datos"] and not any(e["event"] == "capture" for e in sent)
        await stage.handle("controlar_pantalla", {"accion": "tipo_grafica", "grafica": "lineas"})
        assert sent[-1]["chart"] == "line"
    asyncio.run(scenario())


def test_zoom_to_named_object_maps_boxes_from_the_visible_part(monkeypatch):
    monkeypatch.setattr(live_stage, "look_at_image", lambda *a: {
        "respuesta": "Una matrícula", "objetos": [{"label": "matrícula", "box": [0, 0, 500, 1000]}], "motor": "agy",
    })

    async def scenario():
        stage, sent = make_stage()
        await stage._add_panel("photo", "Coche")

        async def deliver(region):
            while not any(e["event"] == "capture" for e in sent):
                await asyncio.sleep(0.01)
            request = next(e for e in sent if e["event"] == "capture")
            stage.hub.pending(request["request"]).set_result((picture(), region))

        look, _ = await asyncio.gather(
            stage.handle("mirar_imagen", {"pregunta": "¿qué pone?"}), deliver((500.0, 500.0, 1000.0, 1000.0)),
        )
        assert look[0]["respuesta"] == "Una matrícula"
        await stage.handle("controlar_pantalla", {"accion": "zoom", "objeto": "la matrícula"})
        assert sent[-1]["box"] == [500, 500, 750, 1000]
        assert len([e for e in sent if e["event"] == "capture"]) == 1  # ya sabía dónde estaba
    asyncio.run(scenario())


def run_camera(monkeypatch, talk):
    monkeypatch.setattr(live_stage, "_CONSENT_TIMEOUT_SEC", 1.0)
    monkeypatch.setattr(live_stage, "_ANSWER_PAUSE_SEC", 0.05)

    async def scenario():
        stage, sent = make_stage()
        opening = asyncio.create_task(stage.handle("abrir_camara", {}))
        await asyncio.sleep(0.02)
        assert sent == [{"event": "camera", "state": "ask"}]
        talk(stage)
        for _ in range(150):
            await asyncio.sleep(0.01)
            if opening.done():
                break
            if {"event": "camera", "state": "open"} in sent:
                stage.on_client({"type": "camera", "state": "on"})
        return (await opening)[0], sent
    return asyncio.run(scenario())


def test_camera_opens_after_a_spoken_yes(monkeypatch):
    def talk(stage):
        stage.ian_spoke()
        stage.heard_user("Sí, ábrela")
    result, sent = run_camera(monkeypatch, talk)
    assert "abierta" in result["estado"] and result["paneles"][0]["tipo"] == "cámara"


@pytest.mark.parametrize("talk", [
    lambda stage: stage.heard_user("abre la cámara, vale"),  # la propia petición no vale como permiso
    lambda stage: (stage.ian_spoke(), stage.heard_user("no, déjalo")),
    lambda stage: stage.on_client({"type": "camera", "state": "on"}),  # nadie lo ha autorizado
    lambda stage: stage.on_client({"type": "camera", "state": "denied"}),
])
def test_camera_stays_closed_without_consent(monkeypatch, talk):
    result, sent = run_camera(monkeypatch, talk)
    assert "cerrada" in result["estado"] and {"event": "camera", "state": "open"} not in sent
    assert sent[-1] == {"event": "camera", "state": "close"}


def test_images_from_the_notes_land_on_screen_and_unreadable_ones_do_not(monkeypatch):
    from src.tools.personal_images import FoundImage

    monkeypatch.setattr(live_stage, "find_personal_images", lambda query, limit, *, vault_path: [
        FoundImage("Moto", "Viajes/Alpes.md", picture()), FoundImage("Rota", "", b"\xff\xd8\xffnada"),
    ])

    async def scenario():
        stage, sent = make_stage()
        stage.container.settings.vault_path = "/notas"
        result, aloud = await stage.handle("buscar_imagenes_notas", {"consulta": "moto"})
        assert aloud and result["nuevos"] == [{"panel": 1, "nota": "Viajes/Alpes.md"}]
        assert [e["panel"]["title"] for e in sent if e["event"] == "panel"] == ["Moto"]
        monkeypatch.setattr(live_stage, "find_personal_images", lambda *a, **k: [])
        result, _ = await stage.handle("buscar_imagenes_notas", {"consulta": "nada"})
        assert "No encuentro" in result["estado"]
    asyncio.run(scenario())


def test_reverse_search_uses_the_visible_image_and_shows_one_results_panel(monkeypatch):
    from src.tools.reverse_image import ReverseImageError, ReverseResult, WebMatch

    seen = []

    def search(jpeg, *, hint, describe):
        seen.append((jpeg, hint))
        return ReverseResult("Es una Vespa.", [
            WebMatch("Vespa 125", "https://example.com/v", "example.com", picture()),
            WebMatch("Sin foto", "https://example.org/v", "example.org", b"no es imagen"),
        ], "")
    monkeypatch.setattr(live_stage, "search_by_image", search)

    async def scenario():
        stage, sent = make_stage()

        async def capture(event):
            return picture(), live_stage._WHOLE
        monkeypatch.setattr(stage, "_capture", capture)
        result, _ = await stage.handle("buscar_por_imagen", {})
        assert "No hay ningún panel" in result["estado"] and not seen
        await stage._add_panel("photo", "Moto")
        result, _ = await stage.handle("buscar_por_imagen", {"pista": "¿qué modelo es?"})
        assert seen == [(picture(), "¿qué modelo es?")] and result["resumen"] == "Es una Vespa."
        panel = next(e["panel"] for e in sent if e["event"] == "panel" and e["panel"]["kind"] == "results")
        assert [bool(m["thumb"]) for m in panel["matches"]] == [True, False]
        assert (await stage.handle("mirar_imagen", {"panel": panel["n"]}))[0]["resumen"] == "Es una Vespa."

        def broken(*args, **kwargs):
            raise ReverseImageError("No ha respondido.")
        monkeypatch.setattr(live_stage, "search_by_image", broken)
        result, _ = await stage.handle("buscar_por_imagen", {"panel": 1})
        assert result["estado"] == "No ha respondido."
        assert [e for e in sent if e["event"] == "looking"][-1]["active"] is False
    asyncio.run(scenario())


def test_gestures_need_the_same_consent_as_the_camera(monkeypatch):
    monkeypatch.setattr(live_stage, "_CONSENT_TIMEOUT_SEC", 0.3)

    async def scenario(allow):
        stage, sent = make_stage()
        asking = asyncio.create_task(stage.handle("control_gestos", {}))
        await asyncio.sleep(0.02)
        assert sent == [{"event": "camera", "state": "ask", "purpose": "gestures"}]
        if allow:
            stage.on_client({"type": "camera", "state": "allowed"})
        stage.on_client({"type": "camera", "state": "on"})
        await asking
        return {"event": "gestures", "active": True} in sent
    assert asyncio.run(scenario(True)) and not asyncio.run(scenario(False))


@pytest.mark.parametrize("asking", [False, True])
def test_camera_opened_with_the_button_gets_exactly_one_panel(asking):
    async def scenario():
        stage, sent = make_stage()
        tool = asyncio.create_task(stage.handle("abrir_camara", {})) if asking else None
        await asyncio.sleep(0.02)
        for state in ("allowed", "user_on", "user_on"):
            stage.on_client({"type": "camera", "state": state})
        await (tool or asyncio.sleep(0.02))
        assert [e["panel"]["kind"] for e in sent if e["event"] == "panel"] == ["camera"]
        await stage.handle("control_gestos", {})  # ya abierta: no vuelve a preguntar
        assert sent[-1] == {"event": "gestures", "active": True}
    asyncio.run(scenario())


def test_photo_needs_an_open_camera():
    async def scenario():
        stage, sent = make_stage()
        result, _ = await stage.handle("hacer_foto", {"pregunta": "¿qué es?"})
        assert "cerrada" in result["estado"] and not sent
    asyncio.run(scenario())


def test_capture_endpoint_only_accepts_expected_images():
    app = FastAPI()
    hub = install_live_stage(app)
    with TestClient(app) as client:
        assert client.post("/api/voice/stage/captures/nadie", content=picture()).status_code == 404
        assert client.get("/api/voice/stage/images/nada").status_code == 404
        image_id = hub.add_image(picture())
        assert client.get(f"/api/voice/stage/images/{image_id}").headers["content-type"] == "image/jpeg"


# ---- visión -------------------------------------------------------------------------


REPLY = '```json\n{"respuesta": "Un gato", "objetos": [{"label": "gato", "box_2d": [10, 20, 300, 400]}, {"label": "roto", "box_2d": [5, 5, 1, 1]}]}\n```'
SETTINGS = SimpleNamespace(agy_bridge_url="http://bridge.invalid", agy_bridge_token="t")


@pytest.fixture(autouse=True)
def fresh_health():
    vision_look._health.clear()


def test_look_uses_agy_first_and_never_the_paid_api(monkeypatch):
    calls = []
    monkeypatch.setattr(vision_look, "check_agy_bridge_health", lambda *a: {"agy_installed": True, "images": True})
    monkeypatch.setattr(vision_look, "call_agy_bridge_prompt", lambda **kw: calls.append(kw) or {"reply": REPLY})
    seen = vision_look.look_at_image(SETTINGS, None, b"jpeg", "¿qué es?")
    assert seen == {"respuesta": "Un gato", "objetos": [{"label": "gato", "box": [10, 20, 300, 400]}], "motor": "agy"}
    assert base64.b64decode(calls[0]["image_b64"]) == b"jpeg" and calls[0]["model"] == "gemini-4-hydrogen-low"


def test_unclosed_json_is_salvaged_and_never_read_aloud():
    seen = vision_look.parse_look('{"respuesta": "Un perro", "objetos": [{"label": "perro", "box_2d": [1, 2, 30, 40]}')
    assert seen == {"respuesta": "Un perro", "objetos": [{"label": "perro", "box": [1, 2, 30, 40]}]}
    assert vision_look.parse_look('{"respuesta": "Un pe') == {"respuesta": "", "objetos": []}
    assert vision_look.parse_look("Un perro")["respuesta"] == "Un perro"


def test_look_does_not_trust_a_bridge_that_would_ignore_the_image(monkeypatch):
    monkeypatch.setattr(vision_look, "check_agy_bridge_health", lambda *a: {"agy_installed": True, "images": False})
    monkeypatch.setattr(vision_look, "call_agy_bridge_prompt", lambda **kw: pytest.fail("respondería a ciegas"))
    client = SimpleNamespace(analyze_image=lambda **kw: REPLY)
    assert vision_look.look_at_image(SETTINGS, client, b"jpeg", "")["motor"] == "api"


def test_bridge_runs_image_prompts_in_a_private_folder_that_disappears(monkeypatch):
    from pathlib import Path
    from scripts import agy_host_bridge as bridge

    seen = {}

    def fake(**kw):
        seen.update(kw, image=(Path(kw["cwd"]) / "imagen.jpg").read_bytes())
        return {"status": "ok"}

    monkeypatch.setattr(bridge, "execute_agy_prompt", fake)
    jpeg = picture()
    result = bridge.execute_agy_image_prompt(image_b64=base64.b64encode(jpeg).decode(), prompt="x", cwd="/etc", use_repo_cwd=True)
    assert result["status"] == "ok" and seen["image"] == jpeg and seen["use_repo_cwd"] is False
    assert seen["cwd"] != "/etc" and not Path(seen["cwd"]).exists()
    assert bridge.execute_agy_image_prompt(image_b64="aG9sYQ==", prompt="x")["status"] == "error"


# ---- navegador en directo ------------------------------------------------------------


def test_live_browser_view_streams_only_its_session_and_cleans_up():
    from src.interfaces.api_browser import _live_events
    from src.tools.browser import BrowserService
    from src.tools.calendar_api import current_session_var

    svc = BrowserService(
        SimpleNamespace(use_mock_llm=True, browser_enabled=True, browser_idle_timeout_sec=120, timezone="Europe/Madrid"),
        mock_pages={"https://ejemplo.com/": "<html><title>Hola</title><body>Hola</body></html>"},
    )

    async def scenario():
        events = _live_events(svc, "web:a")
        assert json.loads((await anext(events))[6:])["open"] is False
        token = current_session_var.set("web:a")
        try:
            assert svc.browser_open("https://ejemplo.com/")["status"] == "ok"
        finally:
            current_session_var.reset(token)
        event = json.loads((await anext(events))[6:])
        assert event["open"] and event["frame"] and event["action"]["kind"] == "open"
        assert svc.live_state("web:otra") is None
        await events.aclose()
        await asyncio.sleep(0.05)
        assert svc.live_state("web:a") is None
    asyncio.run(scenario())


def test_everything_on_screen_reaches_the_traces(monkeypatch):
    monkeypatch.setattr(live_stage, "look_at_image", lambda *a: {"respuesta": "Un pato", "objetos": [], "motor": "agy"})

    async def scenario():
        spans = []
        stage, _ = make_stage()
        stage = LiveStage(stage.container, stage.hub, stage.send, lambda **span: spans.append(span))

        async def capture(event):
            return picture(), live_stage._WHOLE
        monkeypatch.setattr(stage, "_capture", capture)
        await stage._add_panel("photo", "Pato", seen=b"jpeg")
        await stage.handle("mirar_imagen", {"pregunta": "¿qué es?"})
        await stage.handle("hacer_foto", {})
        stage.on_client({"type": "log", "name": "usuario", "data": {"accion": "ampliar", "panel": 1, "con": "mano"}})
        stage.on_client({"type": "log", "name": "error_de_la_página", "data": {"mensaje": "x"}, "error": True})
        stage.on_client({"type": "log", "name": "enorme", "data": "x" * 5000})
        by_name = {span["name"]: span for span in spans}
        assert by_name["pantalla:panel_nuevo"]["image"] == b"jpeg"
        assert by_name["live:visión"]["image"] == picture() and by_name["live:visión"]["output"]["motor"] == "agy"
        look = by_name["live:mirar_imagen"]
        assert look["input"]["argumentos"] == {"pregunta": "¿qué es?"} and look["output"]["respuesta"] == "Un pato"
        assert by_name["live:hacer_foto"]["status"] == "error" and "cerrada" in by_name["live:hacer_foto"]["detail"]
        assert by_name["pantalla:usuario"]["input"]["con"] == "mano"
        assert by_name["pantalla:error_de_la_página"]["status"] == "error" and "pantalla:enorme" not in by_name
    asyncio.run(scenario())
