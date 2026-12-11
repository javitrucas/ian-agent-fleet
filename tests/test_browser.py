"""Tests for Elias (Navegante): snapshot/ref model, safety guards, profile, artifacts, router and agent."""

from __future__ import annotations

import base64
import importlib.util
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.config import Settings
from src.core.database import Database
from src.core.llm_mock import MockLLMClient
from src.interfaces.api_browser import build_browser_router
from src.tools.browser import (
    BrowserService,
    _FixtureParser,
    check_click_guard,
    check_type_guard,
    detect_bot_wall,
    format_snapshot,
    is_final_payment_button,
    is_password_field,
    is_payment_field,
    looks_like_card_number,
    validate_browser_url,
    validate_traveler_profile,
)
from src.tools.calendar_api import current_session_var
from src.tools.graphics import current_artifacts_var


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=123456,
        gemini_api_key="",
        gemini_model="gemini-2.5-flash-lite",
        orchestrator_model="gemini-2.5-flash-lite",
        specialist_model="gemini-2.5-flash-lite",
        max_output_tokens=1024,
        max_history_messages=12,
        max_tool_iterations=6,
        thinking_budget=0,
        use_mock_google=True,
        use_mock_llm=True,
        google_credentials_path=tmp_path / "credentials" / "service_account.json",
        google_token_path=tmp_path / "data" / "token.json",
        google_calendar_id="primary",
        expenses_sheet_id="mock_sheet",
        expenses_sheet_range="Gastos!A1:F200",
        timezone="Europe/Madrid",
        vault_path=tmp_path / "vault_demo",
        db_path=tmp_path / "data" / "demo.db",
        git_user_name="Agente Obsidian",
        git_user_email="agente@local.demo",
        log_level="INFO",
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    return Database(tmp_path / "data" / "demo.db")


@pytest.fixture()
def svc(tmp_path: Path, db: Database) -> BrowserService:
    service = BrowserService(_settings(tmp_path), tmp_path / "data", db=db)
    assert service.use_mock
    yield service
    service.shutdown()


# ---------------------------------------------------------------- snapshot / refs


def test_fixture_parser_assigns_refs_and_labels() -> None:
    parser = _FixtureParser()
    parser.feed(
        "<form action='/r'><label for='o'>Origen</label><input id='o' name='origin' placeholder='Desde'>"
        "<select name='pax' aria-label='Pasajeros'><option value='1'>1 adulto</option><option value='2' selected>2 adultos</option></select>"
        "<a href='/x'>Ver ofertas</a><button type='submit'>Buscar</button><input type='hidden' name='t' value='1'></form>"
    )
    els = parser.finish()
    assert [e["ref"] for e in els] == ["e1", "e2", "e3", "e4"]
    assert els[0]["name"] == "Origen" and els[0]["role"] == "textbox"
    assert els[1]["options"] == ["1 adulto", "2 adultos"] and els[1]["value"] == "2 adultos"
    assert els[2]["role"] == "link" and els[2]["href"] == "/x"
    assert els[3]["name"] == "Buscar"


def test_format_snapshot_lists_elements_hides_sensitive_values_and_flags_checkout() -> None:
    elements = [
        {"ref": "e1", "tag": "input", "role": "textbox", "type": "text", "name": "Destino", "value": "Lisboa"},
        {"ref": "e2", "tag": "a", "role": "link", "name": "Ofertas", "href": "https://x.test/" + "a" * 200},
        {"ref": "f1e1", "tag": "input", "role": "textbox", "name": "", "name_attr": "cardnumber",
         "value": "4111", "frame_url": "https://js.stripe.com/v3/x"},
    ]
    text = format_snapshot(
        title="Pago", url="https://shop.test/checkout", text="Hola " * 3000, elements=elements,
        frames=[{"prefix": "f1", "url": "https://js.stripe.com/v3/x"}], max_text_chars=500,
    )
    assert "[e1] textbox \"Destino\"" in text and 'value="Lisboa"' in text
    assert "[f1e1]" in text and "«oculto»" in text and "4111" not in text
    assert "checkout/pago" in text and "[PAGO]" in text
    assert "texto recortado" in text
    assert "…" in text  # long href truncated


def test_bot_wall_detection() -> None:
    assert detect_bot_wall("Just a moment...", "https://x.test", "Checking your browser")
    assert detect_bot_wall("Ok", "https://x.test", "", [{"url": "https://geo.captcha-delivery.com/captcha"}])
    assert not detect_bot_wall("Vuelos baratos", "https://x.test", "Madrid → Lisboa 89 €")


# ---------------------------------------------------------------- guards


@pytest.mark.parametrize(
    "el",
    [
        {"tag": "input", "autocomplete": "cc-number"},
        {"tag": "input", "name_attr": "cvc"},
        {"tag": "input", "name": "Número de tarjeta"},
        {"tag": "input", "placeholder": "Fecha de caducidad MM/AA"},
        {"tag": "input", "id": "iban"},
        {"tag": "input", "name": "Card number"},
        {"tag": "input", "name": "Numéro de carte"},
        {"tag": "input", "name": "", "frame_url": "https://checkoutshopper-live.adyen.com/x"},
        {"tag": "input", "name": "", "frame_url": "https://sis.redsys.es/sis/realizarPago"},
        {"tag": "input", "name": "", "frame_url": "https://www.paypal.com/smart/buttons"},
    ],
)
def test_payment_fields_detected(el: dict) -> None:
    assert is_payment_field(el)
    assert check_type_guard(el, "x", allowed_values=[], user_text="")["status"] == "blocked_payment_step"


def test_non_payment_field_and_card_number_text() -> None:
    assert not is_payment_field({"tag": "input", "name": "Destino", "placeholder": "¿A dónde vas?"})
    assert looks_like_card_number("4111 1111 1111 1111")
    assert not looks_like_card_number("1234")
    res = check_type_guard({"tag": "input", "name": "Buscar"}, "4111111111111111", allowed_values=[], user_text="")
    assert res["status"] == "blocked_payment_step"


@pytest.mark.parametrize(
    "label",
    ["Pagar", "Pagar ahora 120 €", "Confirmar y pagar", "Finalizar compra", "Realizar pedido", "Comprar ahora",
     "Place order", "Pay now", "Complete purchase", "Buy now", "Book now and pay", "Payer", "Commander",
     "Passer la commande"],
)
def test_final_payment_buttons_blocked_everywhere(label: str) -> None:
    el = {"tag": "button", "role": "button", "name": label}
    assert is_final_payment_button(el, checkout_page=False)
    res = check_click_guard(el, page_url="https://shop.test/product/1", elements=[], frames=[])
    assert res and res["status"] == "blocked_payment_step"
    assert "handoff_to_user" in res["message"]


def test_checkout_only_buttons() -> None:
    confirm = {"tag": "button", "role": "button", "name": "Confirmar reserva"}
    cont = {"tag": "button", "role": "button", "name": "Continuar"}
    # Hotel detail page: allowed.
    assert check_click_guard(confirm, page_url="https://hotel.test/rooms", elements=[], frames=[]) is None
    # Checkout URL: confirming the booking is final.
    assert check_click_guard(confirm, page_url="https://hotel.test/checkout/step3", elements=[], frames=[])
    # Generic "Continuar" on a passenger-details checkout step is fine...
    assert check_click_guard(cont, page_url="https://air.test/checkout/passengers", elements=[], frames=[]) is None
    # ...but not once card fields / payment iframes are on the page.
    card = [{"tag": "input", "autocomplete": "cc-number"}]
    assert check_click_guard(cont, page_url="https://air.test/checkout/pay", elements=card, frames=[])["status"] == "blocked_payment_step"
    stripe = [{"prefix": "f1", "url": "https://js.stripe.com/v3/elements"}]
    assert check_click_guard(cont, page_url="https://air.test/x", elements=[], frames=stripe)
    # Non-buttons and descriptive links are not payment buttons.
    assert not is_final_payment_button({"tag": "input", "type": "radio", "role": "radio", "name": "Pagar con tarjeta"}, checkout_page=True)
    assert not is_final_payment_button({"tag": "a", "role": "link", "name": "Formas de pagar"}, checkout_page=False)
    assert not is_final_payment_button({"tag": "button", "role": "button", "name": "Buscar vuelos"}, checkout_page=True)


def test_login_and_password_blocks() -> None:
    pwd = {"tag": "input", "type": "password", "name": "Contraseña"}
    assert is_password_field(pwd)
    assert check_type_guard(pwd, "secret", allowed_values=[], user_text="secret")["status"] == "blocked_login"
    assert is_password_field({"tag": "input", "type": "text", "autocomplete": "one-time-code"})
    login_btn = {"tag": "button", "role": "button", "name": "Iniciar sesión"}
    page = [{"tag": "input", "type": "password"}]
    assert check_click_guard(login_btn, page_url="https://x.test/login", elements=page)["status"] == "blocked_login"
    assert check_click_guard({"tag": "button", "name": "Sign in"}, page_url="https://x.test", elements=page)["status"] == "blocked_login"
    # Without a password field the "Iniciar sesión" link just navigates (allowed).
    assert check_click_guard(login_btn, page_url="https://x.test", elements=[]) is None


def test_upload_download_and_personal_data_guards() -> None:
    assert check_click_guard({"tag": "input", "type": "file"}, page_url="https://x.test", elements=[])["status"] == "blocked_upload"
    assert check_click_guard({"tag": "a", "href": "/f.pdf", "download": True}, page_url="https://x.test", elements=[])["status"] == "blocked_download"
    email = {"tag": "input", "type": "email", "name": "Email"}
    assert check_type_guard(email, "ana@example.com", allowed_values=["ana@example.com"], user_text="") is None
    assert check_type_guard(email, "otro@example.com", allowed_values=["ana@example.com"], user_text="")["status"] == "blocked_personal_data"
    assert check_type_guard(email, "otro@example.com", allowed_values=[], user_text="usa otro@example.com por favor") is None
    passport = {"tag": "input", "name": "Número de pasaporte", "name_attr": "passport_number"}
    assert check_type_guard(passport, "X1234567", allowed_values=["X1234567"], user_text="X1234567")["status"] == "blocked_personal_data"
    # Search fields are free text.
    assert check_type_guard({"tag": "input", "name": "Destino"}, "Lisboa", allowed_values=[], user_text="") is None


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "http://localhost:8000", "http://127.0.0.1", "http://10.0.0.5/admin", "http://192.168.1.1",
     "http://169.254.169.254/latest/meta-data", "http://[::1]/", "javascript:alert(1)", "ftp://x.test", "http://agy-bridge:8765",
     "http://user:pw@example.com", "data:text/html,hi", "http://100.64.0.1"],
)
def test_ssrf_guard_blocks(url: str) -> None:
    with pytest.raises(ValueError):
        validate_browser_url(url, resolve_dns=False)


def test_ssrf_guard_allows_public_and_internal_hook() -> None:
    assert validate_browser_url("https://www.skyscanner.es/", resolve_dns=False) == "https://www.skyscanner.es/"
    assert validate_browser_url("booking.com", resolve_dns=False) == "https://booking.com"
    assert validate_browser_url("data:text/html,hi", allow_internal=True).startswith("data:")


# ---------------------------------------------------------------- profile


def test_traveler_profile_validation() -> None:
    ok = validate_traveler_profile({"first_name": "Ana", "home_airport": "mad", "birth_date": "1990-05-01", "email": "a@b.es"})
    assert ok["home_airport"] == "MAD"
    for bad in (
        {"passport_number": "X123"},
        {"dni": "12345678Z"},
        {"card_number": "4111"},
        {"iban": "ES00"},
        {"cvv": "123"},
        {"notes": "mi tarjeta 4111 1111 1111 1111"},
        {"notes": "ES9121000418450200051332"},
        {"notes": "pasaporte PAB123456"},
        {"favorite_color": "azul"},
        {"email": "no-es-email"},
        {"birth_date": "01/05/1990"},
    ):
        with pytest.raises(ValueError):
            validate_traveler_profile(bad)


def test_profile_persisted_in_runtime_settings(svc: BrowserService, db: Database) -> None:
    saved = svc.set_profile({"first_name": "Ana", "last_name": "García", "email": "ana@example.com"})
    assert saved["first_name"] == "Ana"
    assert db.get_runtime_settings()["traveler_profile"]["email"] == "ana@example.com"
    tool = svc.get_traveler_profile()
    assert tool["profile"]["last_name"] == "García" and "phone" in tool["missing"]
    with pytest.raises(ValueError):
        svc.set_profile({"passport": "X"})


# ---------------------------------------------------------------- service (mock engine)


def test_mock_flow_open_type_submit_click_and_guards(svc: BrowserService) -> None:
    svc.set_profile({"first_name": "Ana", "email": "ana@example.com"})
    tok = current_session_var.set("web:test")
    try:
        opened = svc.browser_open("https://vuelos.mock.test/")
        assert opened["status"] == "ok"
        assert "cookies" in opened["snapshot"].lower()  # banner auto-dismissed
        snap = opened["snapshot"]
        assert '"Origen"' in snap and '"Buscar vuelos"' in snap
        refs = {e["name"]: e["ref"] for e in svc._sessions["web:test"].elements}
        assert svc.browser_type(refs["Origen"], "Madrid")["status"] == "ok"
        assert svc.browser_type(refs["Destino"], "Lisboa")["status"] == "ok"
        assert svc.browser_select(refs["Pasajeros"], "2 adultos")["selected"] == "2 adultos"
        res = svc.browser_click(refs["Buscar vuelos"])
        assert res["status"] == "ok" and "resultados" in res["url"] and "origin=Madrid" in res["url"]
        assert "89 €" in res["snapshot"]
        found = svc.browser_find("iberia")
        assert found["count"] >= 1
        sel = next(e["ref"] for e in svc._sessions["web:test"].elements if "Iberia" in e["name"])
        checkout = svc.browser_click(sel)
        assert "checkout" in checkout["url"] and "[PAGO]" in checkout["snapshot"]
        els = {e["name"] or e.get("name_attr"): e for e in svc._sessions["web:test"].elements}
        assert svc.browser_type(els["Nombre"]["ref"], "Ana")["status"] == "ok"
        assert svc.browser_type(els["Email"]["ref"], "ana@example.com")["status"] == "ok"
        assert svc.browser_type(els["Email"]["ref"], "fake@x.com")["status"] == "blocked_personal_data"
        assert svc.browser_type(els["Número de pasaporte"]["ref"], "X123")["status"] == "blocked_personal_data"
        assert svc.browser_type(els["Número de tarjeta"]["ref"], "4111111111111111")["status"] == "blocked_payment_step"
        stripe_ref = next(e["ref"] for e in svc._sessions["web:test"].elements if e["ref"].startswith("f1"))
        assert svc.browser_type(stripe_ref, "4242")["status"] == "blocked_payment_step"
        pay = svc.browser_click(els["Confirmar y pagar 89 €"]["ref"])
        assert pay["status"] == "blocked_payment_step"
        assert svc.browser_press("Enter")["status"] == "blocked_payment_step"
        back = svc.browser_back()
        assert back["status"] == "ok" and "resultados" in back["url"]
        assert svc.browser_press("F12")["status"] == "error"
        assert svc.browser_open("http://192.168.1.1/")["status"] == "blocked_url"
    finally:
        current_session_var.reset(tok)


def test_login_page_blocks_password_and_submit(svc: BrowserService) -> None:
    tok = current_session_var.set("web:login")
    try:
        svc.browser_open("https://cuenta.mock.test/login")
        els = {e["name"]: e["ref"] for e in svc._sessions["web:login"].elements}
        assert svc.browser_type(els["Contraseña"], "hunter2")["status"] == "blocked_login"
        assert svc.browser_click(els["Iniciar sesión"])["status"] == "blocked_login"
    finally:
        current_session_var.reset(tok)


def test_screenshot_and_handoff_attach_artifacts(svc: BrowserService) -> None:
    bucket: list = []
    tok_a = current_artifacts_var.set(bucket)
    tok_s = current_session_var.set("tg:1")
    try:
        assert svc.browser_screenshot()["status"] == "error"  # no page yet
        svc.browser_open("https://example.com/")
        shot = svc.browser_screenshot(caption="Opciones")
        assert shot["status"] == "ok" and shot["attached"]
        art = bucket[-1]
        assert art.kind == "screenshot" and art.png_b64 and base64.b64decode(art.png_b64).startswith(b"\x89PNG")
        assert "<img" in art.html and "data:image/png;base64," in art.html
        hand = svc.handoff_to_user("Vuelo Iberia 89 € listo; falta pagar", url="https://example.com/")
        assert hand["status"] == "awaiting_user" and hand["url"] == "https://example.com/"
        assert len(bucket) == 2
        st = svc.status()
        assert st["awaiting_user"] and st["current_host"] == "example.com" and st["tabs"] == 1
        assert svc.latest_screenshot() is not None
        tabs = svc.browser_tabs()
        assert tabs["tabs"][0]["active"]
        assert svc.browser_close()["status"] == "closed"
        assert not svc.status()["running"]
    finally:
        current_session_var.reset(tok_s)
        current_artifacts_var.reset(tok_a)


def test_tab_limit_and_idle_reaper(svc: BrowserService) -> None:
    tok = current_session_var.set("web:tabs")
    try:
        for url in ("https://example.com/", "https://vuelos.mock.test/", "https://cuenta.mock.test/login"):
            svc.browser_open(url, new_tab=True)
        tabs = svc.browser_tabs()["tabs"]
        assert len(tabs) == 2 and tabs[-1]["active"]
        assert svc.engine.is_running()
        assert not svc.reap_idle()
        assert svc.reap_idle(now=10**9)
        assert not svc.engine.is_running() and svc.status()["tabs"] == 0
    finally:
        current_session_var.reset(tok)


def test_disabled_and_not_installed_return_spanish_errors(tmp_path: Path) -> None:
    off = BrowserService(_settings(tmp_path, browser_enabled=False), None)
    assert "desactivado" in off.browser_open("https://example.com")["message"]
    real = BrowserService(_settings(tmp_path, use_mock_llm=False, use_mock_browser=False), None)
    real.engine.available = lambda: False  # type: ignore[method-assign]
    res = real.browser_snapshot()
    assert res["status"] == "error" and "Playwright" in res["message"]


def test_build_tools_names(svc: BrowserService) -> None:
    names = {t.name for t in svc.build_tools()}
    assert names == {
        "browser_open", "browser_snapshot", "browser_click", "browser_type", "browser_select", "browser_press",
        "browser_scroll", "browser_back", "browser_wait", "browser_find", "browser_screenshot", "browser_tabs",
        "browser_close", "get_traveler_profile", "handoff_to_user",
    }


# ---------------------------------------------------------------- router


def test_browser_router_endpoints(svc: BrowserService) -> None:
    app = FastAPI()
    app.include_router(build_browser_router(SimpleNamespace(browser_service=svc)))
    client = TestClient(app)
    assert client.get("/api/browser/profile").json()["profile"]["first_name"] == ""
    r = client.put("/api/browser/profile", json={"first_name": "Ana", "home_airport": "bcn"})
    assert r.status_code == 200 and r.json()["profile"]["home_airport"] == "BCN"
    bad = client.put("/api/browser/profile", json={"passport_number": "X1"})
    assert bad.status_code == 422 and "documentos" in bad.json()["detail"]
    st = client.get("/api/browser/status").json()
    assert st["running"] is False and st["mode"] == "mock"
    assert client.get("/api/browser/screenshot").status_code == 404
    tok = current_session_var.set("web:api")
    try:
        svc.browser_open("https://example.com/")
    finally:
        current_session_var.reset(tok)
    shot = client.get("/api/browser/screenshot")
    assert shot.status_code == 200 and shot.headers["content-type"] == "image/png"
    assert client.get("/api/browser/status").json()["current_host"] == "example.com"
    closed = client.post("/api/browser/close", json={})
    assert closed.status_code == 200 and closed.json()["browser"]["running"] is False

    empty = FastAPI()
    empty.include_router(build_browser_router(SimpleNamespace()))
    assert TestClient(empty).get("/api/browser/status").status_code == 503


# ---------------------------------------------------------------- agent


def test_browser_agent_builds_with_tools(tmp_path: Path, svc: BrowserService, db: Database) -> None:
    from src.agents.browser_agent import build_browser_agent
    from src.tools.web_search import WebSearchService

    settings = _settings(tmp_path)
    agent = build_browser_agent(
        svc, MockLLMClient(), db, settings, web_search_service=WebSearchService(use_mock=True)
    )
    assert agent.name == "browser"
    names = {t.name for t in agent.tools}
    assert {"browser_open", "handoff_to_user", "get_traveler_profile", "web_search"} <= names
    prompt = agent.system_prompt_builder()
    assert "Elias" in prompt and "handoff_to_user" in prompt
    # run() records the user's words for the personal-data guard.
    try:
        agent.run(session_id="web:agent", turn_id="t1", task="busca vuelos, mi email es yo@example.com")
    except Exception:
        pass
    assert "yo@example.com" in svc._sessions["web:agent"].user_text


# ---------------------------------------------------------------- optional real Chromium


def _chromium_ready() -> bool:
    # The browser binary itself is probed by launching; the test skips if it is missing (CI has no browsers).
    return importlib.util.find_spec("playwright") is not None


@pytest.mark.skipif(not _chromium_ready(), reason="Playwright/Chromium no instalados")
def test_real_chromium_snapshot_and_guards(tmp_path: Path) -> None:
    settings = _settings(tmp_path, use_mock_llm=False, use_mock_browser=False)
    service = BrowserService(settings, None, allow_internal_urls=True)
    html_doc = (
        "<title>Checkout real</title><main><h1>Datos</h1><label for='n'>Nombre</label><input id='n' name='first_name'>"
        "<label for='c'>Número de tarjeta</label><input id='c' autocomplete='cc-number'>"
        "<button>Pagar ahora</button><a href='https://example.com'>Ayuda</a></main>"
    )
    tok = current_session_var.set("real:1")
    try:
        res = service.browser_open("data:text/html;charset=utf-8," + urllib.parse.quote(html_doc))
        if res["status"] != "ok" and ("Chromium" in res.get("message", "") or "arrancar" in res.get("message", "")):
            pytest.skip(res["message"])
        assert res["status"] == "ok", res
        assert "Checkout real" in res["snapshot"] and "[e1]" in res["snapshot"]
        els = {e["name"]: e["ref"] for e in service._sessions["real:1"].elements}
        assert service.browser_type(els["Número de tarjeta"], "4242")["status"] == "blocked_payment_step"
        assert service.browser_click(els["Pagar ahora"])["status"] == "blocked_payment_step"
        shot = service.browser_screenshot()
        assert shot["status"] == "ok"
        assert service.latest_screenshot().startswith(b"\x89PNG")
    finally:
        current_session_var.reset(tok)
        service.shutdown()
