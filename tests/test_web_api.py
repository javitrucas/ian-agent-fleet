"""Tests for the FastAPI local Web UI backend and financial analytics."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.config import Settings
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from src.tools.finance_api import FinanceService


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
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


def test_finance_dashboard_analytics_mock_data(tmp_path: Path) -> None:
    svc = FinanceService(
        credentials_path=tmp_path / "creds.json",
        token_path=tmp_path / "tok.json",
        sheet_id="mock",
        sheet_range="Gastos!A1:F200",
        use_mock=True,
    )
    data = svc.get_dashboard_analytics()

    assert data["mode"] == "mock"
    assert data["selected_month"]
    assert data["kpis"]["total_consumption"] > 0
    assert len(data["daily_timeline"]) >= 28

    # Cumulative timeline must be monotonically non-decreasing where populated
    cum_values = [d["cumulative_spend"] for d in data["daily_timeline"] if d["cumulative_spend"] is not None]
    assert cum_values == sorted(cum_values)

    # Sankey should include nodes and links
    node_ids = {n["id"] for n in data["sankey"]["nodes"]}
    assert "Ingresos" in node_ids
    assert len(data["sankey"]["links"]) >= 1
    assert data["category_comparison"]
    assert data["weekly_rhythm"]["weekday"]["label"] == "Laborables (L-J)"
    assert data["weekly_rhythm"]["weekend"]["label"] == "Fin de Semana (V-D)"


def test_web_api_endpoints_and_sse_chat(tmp_path: Path) -> None:
    dist_dir = tmp_path / "web_dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "index.html").write_text("<html><body>Ian UI</body></html>", encoding="utf-8")

    container = build_app_container(_make_settings(tmp_path))
    try:
        app = create_web_app(container, static_dir=dist_dir)
        client = TestClient(app)

        # Health
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        # SPA index fallback
        r_root = client.get("/")
        assert r_root.status_code == 200
        assert "Ian UI" in r_root.text

        # Calendar
        r_cal = client.get("/api/calendar?days=14")
        assert r_cal.status_code == 200
        cal_json = r_cal.json()
        assert "events" in cal_json
        assert len(cal_json["events"]) >= 1

        # Notes list & content
        r_notes = client.get("/api/notes")
        assert r_notes.status_code == 200
        notes_json = r_notes.json()
        assert "01_Proyectos" in notes_json["folders"]
        assert notes_json["count"] >= 1

        first_path = notes_json["notes"][0]["path"]
        r_note_read = client.get("/api/notes/content", params={"path": first_path})
        assert r_note_read.status_code == 200
        assert "content" in r_note_read.json()

        r_note_missing = client.get("/api/notes/content", params={"path": "00_Inbox/no-existe.md"})
        assert r_note_missing.status_code == 404

        r_note_traversal = client.get("/api/notes/content", params={"path": "../secret.md"})
        assert r_note_traversal.status_code == 400

        # Finances
        r_fin = client.get("/api/finances")
        assert r_fin.status_code == 200
        fin_json = r_fin.json()
        assert fin_json["kpis"]["total_consumption"] > 0
        assert fin_json["daily_timeline"]

        # Memory
        r_mem = client.get("/api/memory")
        assert r_mem.status_code == 200

        # SSE Chat + Pending Confirmation flow
        with client.stream(
            "POST",
            "/api/chat",
            json={"message": "Elimina el primer evento del calendario", "session_id": "web:test", "speak": False},
        ) as stream_resp:
            assert stream_resp.status_code == 200
            events = []
            for line in stream_resp.iter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[len("data: ") :]))

        event_types = [ev["type"] for ev in events]
        assert "thinking" in event_types
        assert "tool_start" in event_types  # Ian runs the agenda tools itself
        assert event_types[-1] == "reply"
        reply_ev = events[-1]
        assert len(reply_ev["pending_confirmations"]) == 1
        conf_id = reply_ev["pending_confirmations"][0]["confirmation_id"]

        # Confirm via REST endpoint
        r_conf = client.post(
            f"/api/confirmations/{conf_id}",
            json={"session_id": "web:test", "approve": True, "allow_overlap": False},
        )
        assert r_conf.status_code == 200
        assert "Acción confirmada" in r_conf.json()["reply"]

        # Audio chat endpoint (mock STT -> speaks automatically under match_input policy)
        r_audio = client.post(
            "/api/chat/audio",
            files={"audio": ("voz.ogg", b"fake-audio-bytes", "audio/ogg")},
            data={"session_id": "web:test"},
        )
        assert r_audio.status_code == 200
        audio_json = r_audio.json()
        assert audio_json["transcript"]
        assert audio_json["audio_b64"] is not None

        # Text chat under default match_input policy -> text only (audio_b64 is None)
        with client.stream(
            "POST",
            "/api/chat",
            json={"message": "Hazme una gráfica comparativa de gastos", "session_id": "web:test"},
        ) as gfx_resp:
            assert gfx_resp.status_code == 200
            gfx_events = [json.loads(line[6:]) for line in gfx_resp.iter_lines() if line.startswith("data: ")]

        gfx_reply = gfx_events[-1]
        assert gfx_reply["type"] == "reply"
        assert gfx_reply["audio_b64"] is None
        assert "graphics" in gfx_reply["agents_used"]
        assert len(gfx_reply["visual_artifacts"]) == 1
        assert "<svg" in gfx_reply["visual_artifacts"][0]["svg"]
        assert "<html" in gfx_reply["visual_artifacts"][0]["html"].lower()

        # Chat history includes in_active_context flags and clearing works
        r_hist = client.get("/api/chat/history", params={"session_id": "web:test"})
        assert r_hist.status_code == 200
        assert r_hist.json()["count"] >= 4
        assert all("in_active_context" in m for m in r_hist.json()["messages"])

        # Agents catalog & Inspector endpoint
        r_agents = client.get("/api/agents")
        assert r_agents.status_code == 200
        agent_ids = {a["id"] for a in r_agents.json()["agents"]}
        assert agent_ids == {"orchestrator", "graphics", "browser", "engineer"}

        r_natalia = client.get("/api/agents/graphics")
        assert r_natalia.status_code == 200
        natalia_data = r_natalia.json()
        assert natalia_data["name"] == "Natalia"
        assert natalia_data["profession"] == "Analista de datos"
        assert natalia_data["voice"].startswith("es-ES-")
        assert natalia_data["metrics"]["runs_count"] >= 1

        # Backend overview
        r_backend = client.get("/api/backend/overview")
        assert r_backend.status_code == 200
        assert r_backend.json()["totals"]["total_messages"] >= 1

        # Runtime settings update (theme + voice_reply_policy + max_history_messages)
        r_patch = client.patch(
            "/api/settings",
            json={
                "theme": "light",
                "voice_reply_policy": "always",
                "max_history_messages": 16,
                "agent_models": {"graphics": "gemini-2.5-flash"},
            },
        )
        assert r_patch.status_code == 200
        patched = r_patch.json()
        assert patched["theme"] == "light"
        assert patched["voice_reply_policy"] == "always"
        assert patched["max_history_messages"] == 16
        assert patched["agent_models"]["graphics"] == "gemini-2.5-flash"

        # Text chat with voice_reply_policy='always' now synthesizes TTS
        with client.stream(
            "POST",
            "/api/chat",
            json={"message": "Hola Ian", "session_id": "web:test"},
        ) as always_resp:
            always_events = [json.loads(line[6:]) for line in always_resp.iter_lines() if line.startswith("data: ")]
        assert always_events[-1]["audio_b64"] is not None

        # Quick create calendar event endpoint & history clear
        r_new_ev = client.post(
            "/api/calendar/events",
            json={
                "title": "Revisión UI",
                "start_iso": "2026-12-28T10:00:00+00:00",
                "end_iso": "2026-12-28T11:00:00+00:00",
                "allow_overlap": True,
                "session_id": "web:test",
            },
        )
        assert r_new_ev.status_code == 200

        r_del_hist = client.delete("/api/chat/history", params={"session_id": "web:test"})
        assert r_del_hist.status_code == 200
        assert r_del_hist.json()["deleted"] >= 1
    finally:
        container.db.close()


def test_agent_catalog_voices_are_all_spain_es() -> None:
    from src.core.agent_catalog import AGENT_CATALOG
    from src.core.tts import EdgeTTSProvider

    provider = EdgeTTSProvider()
    for agent_id, prof in AGENT_CATALOG.items():
        assert prof.voice.startswith("es-ES-"), f"{agent_id} debe usar voz de España (es-ES)"
        voice, rate, pitch = provider._resolve_voice_params(agent_id)
        assert voice == prof.voice
        assert rate == prof.rate
        assert pitch == prof.pitch


def test_web_api_audio_wav_and_no_speech(tmp_path: Path, monkeypatch) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        app = create_web_app(container, static_dir=tmp_path)
        client = TestClient(app)

        # Valid 16kHz WAV payload returns stt_status="ok" + TTS audio
        r_ok = client.post(
            "/api/chat/audio",
            files={"audio": ("call_turn.wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav")},
            data={"session_id": "web:wavtest"},
        )
        assert r_ok.status_code == 200
        body_ok = r_ok.json()
        assert body_ok["stt_status"] == "ok"
        assert body_ok["transcript"]
        assert body_ok["audio_b64"] is not None

        # [SIN_VOZ] returns stt_status="no_speech" and omits TTS audio loop
        monkeypatch.setattr(container.orchestrator.llm_client, "transcribe_audio", lambda **_kw: "[SIN_VOZ]")
        r_silent = client.post(
            "/api/chat/audio",
            files={"audio": ("call_turn.wav", b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav")},
            data={"session_id": "web:wavtest"},
        )
        assert r_silent.status_code == 200
        body_silent = r_silent.json()
        assert body_silent["stt_status"] == "no_speech"
        assert body_silent["transcript"] == ""
        assert body_silent["audio_b64"] is None

        # Notes graph endpoint
        r_graph = client.get("/api/notes/graph")
        assert r_graph.status_code == 200
        g_json = r_graph.json()
        assert "nodes" in g_json
        assert "edges" in g_json
        assert "tags" in g_json
        assert len(g_json["nodes"]) >= 1

        # Custom agent personality / prompt persistence
        r_prompt = client.patch(
            "/api/agents/graphics/prompt",
            json={"custom_instructions": "Agrupa recetas en 04_Recursos/Recetas y añade wikilinks."},
        )
        assert r_prompt.status_code == 200
        assert r_prompt.json()["custom_instructions"].startswith("Agrupa recetas")

        r_lib = client.get("/api/agents/graphics")
        assert r_lib.status_code == 200
        assert "Agrupa recetas en 04_Recursos/Recetas" in r_lib.json()["custom_instructions"]
        assert "Agrupa recetas en 04_Recursos/Recetas" in r_lib.json()["system_prompt_preview"]

        # Reminders + Web Notifications Inbox API
        created_rem = container.reminder_service.create_reminder(
            title="Comprar café en grano",
            due_at="",
            notes="Tueste natural",
            sync_to_personal_calendar=False,
        )
        rem_id = created_rem["reminder"]["id"]
        notif = container.db.create_notification(
            title="Recordatorio: Comprar café en grano",
            body="Tueste natural",
            kind="reminder",
            source_agent="librarian",
            reminder_id=rem_id,
            link_path=created_rem["obsidian_path"],
        )
        r_notifs = client.get("/api/notifications")
        assert r_notifs.status_code == 200
        n_json = r_notifs.json()
        assert n_json["unread_count"] >= 1
        assert any(n["id"] == notif["id"] for n in n_json["notifications"])
        assert any(r["id"] == rem_id for r in n_json["reminders"])
        # Dates are shown in the user's timezone, so the inbox says which one it is.
        assert n_json["timezone"] == str(container.settings.timezone)

        r_read_one = client.post(f"/api/notifications/{notif['id']}/read")
        assert r_read_one.status_code == 200
        assert r_read_one.json()["unread_count"] == 0

        r_complete = client.post(f"/api/reminders/{rem_id}/complete")
        assert r_complete.status_code == 200
        assert r_complete.json()["reminder"]["status"] == "done"

        # Dynamic folders exposed by /api/notes
        r_notes_dyn = client.get("/api/notes")
        assert r_notes_dyn.status_code == 200
        assert "Recordatorios" in r_notes_dyn.json()["folders"]

        # Hybrid memory API CRUD + anti-noise validation
        r_mem_bad = client.post(
            "/api/memory/preferences",
            json={"scope": "global", "pref_key": "saludo", "rule_text": "Hola"},
        )
        assert r_mem_bad.status_code == 400

        r_pref_ok = client.post(
            "/api/memory/preferences",
            json={
                "scope": "calendar",
                "pref_key": "vista_defecto",
                "rule_text": "Mostrar resumen semanal cuando pregunte en general.",
            },
        )
        assert r_pref_ok.status_code == 200
        pref_id = r_pref_ok.json()["preference"]["id"]

        r_fact_ok = client.post(
            "/api/memory/facts",
            json={
                "category": "perfil",
                "fact_key": "ciudad_base",
                "summary": "Vive actualmente en Dublín y viaja a España en vacaciones.",
                "tags": ["dublin", "viajes"],
            },
        )
        assert r_fact_ok.status_code == 200
        fact_id = r_fact_ok.json()["fact"]["id"]

        r_mem_get = client.get("/api/memory?q=dublin")
        assert r_mem_get.status_code == 200
        m_json = r_mem_get.json()
        assert m_json["count"] >= 1
        assert m_json["facts_count"] >= 1
        assert m_json["search"]["count"] >= 1

        r_del_fact = client.delete(f"/api/memory/facts/{fact_id}")
        assert r_del_fact.status_code == 200
        r_del_pref = client.delete(f"/api/memory/preferences/{pref_id}")
        assert r_del_pref.status_code == 200

        r_learn = client.post("/api/memory/learn", json={"session_id": "web:test", "limit": 8})
        assert r_learn.status_code == 200
        assert "history_facts" in r_learn.json()

        # Engineer planning vs Antigravity SDK model + writing tone persistence
        r_cfg = client.patch(
            "/api/settings",
            json={
                "writing_tone": "directo",
                "agent_models": {"orchestrator": "gemini-4-hydrogen", "engineer": "gemini-3.1-pro-preview"},
                "engineer_sdk_model": "gemini-4-hydrogen",
                "engineer_use_vertex": True,
            },
        )
        assert r_cfg.status_code == 200
        cfg_json = r_cfg.json()
        assert cfg_json["writing_tone"] == "directo"
        assert cfg_json["agent_models"]["orchestrator"] == "gemini-4-hydrogen"
        assert cfg_json["agent_models"]["engineer"] == "gemini-3.1-pro-preview"
        assert cfg_json["engineer_sdk_model"] == "gemini-4-hydrogen"
        assert cfg_json["engineer_use_vertex"] is True
        assert any(m["id"] == "gemini-4-hydrogen" for m in cfg_json["available_sdk_models"])

        r_bad_tone = client.patch("/api/settings", json={"writing_tone": "alienigena"})
        assert r_bad_tone.status_code == 400

        # Non-blocking TTS streaming: 'reply' must arrive BEFORE 'reply_audio' under voice_reply_policy='always'
        client.patch("/api/settings", json={"voice_reply_policy": "always"})
        with client.stream(
            "POST",
            "/api/chat",
            json={"message": "Resume mis gastos del mes", "session_id": "web:test"},
        ) as stream_tts:
            assert stream_tts.status_code == 200
            tts_events = [json.loads(ln[len("data: ") :]) for ln in stream_tts.iter_lines() if ln.startswith("data: ")]
        tts_types = [e["type"] for e in tts_events]
        assert "reply" in tts_types
        assert "reply_audio" in tts_types
        assert tts_types.index("reply") < tts_types.index("reply_audio")
    finally:
        container.db.close()


def test_conversations_crud_and_auto_titling(tmp_path: Path) -> None:
    container = build_app_container(_make_settings(tmp_path))
    try:
        app = create_web_app(container)
        client = TestClient(app)

        # Default list should ensure web:local exists
        r_list = client.get("/api/conversations")
        assert r_list.status_code == 200
        convs = r_list.json()["conversations"]
        assert any(c["session_id"] == "web:local" for c in convs)

        # Create new conversation
        r_create = client.post("/api/conversations", json={"title": "Plan Home Lab"})
        assert r_create.status_code == 200
        created = r_create.json()["conversation"]
        sid = created["session_id"]
        assert created["title"] == "Plan Home Lab"

        # Send a message in another newly created conversation to test auto-titling
        r_create_auto = client.post("/api/conversations", json={})
        assert r_create_auto.status_code == 200
        auto_sid = r_create_auto.json()["conversation"]["session_id"]
        with client.stream(
            "POST",
            "/api/chat",
            json={"message": "Revisa mis notas de arquitectura del servidor", "session_id": auto_sid, "speak": False},
        ) as resp:
            assert resp.status_code == 200
            for _ in resp.iter_lines():
                pass

        r_list_after = client.get("/api/conversations")
        assert r_list_after.status_code == 200
        by_id = {c["session_id"]: c for c in r_list_after.json()["conversations"]}
        assert auto_sid in by_id
        assert "arquitectura" in by_id[auto_sid]["title"].lower()
        assert by_id[auto_sid]["message_count"] >= 2

        # Rename conversation
        r_patch = client.patch(f"/api/conversations/{sid}", json={"title": "Home Lab v2"})
        assert r_patch.status_code == 200
        assert r_patch.json()["conversation"]["title"] == "Home Lab v2"

        # Delete custom conversation
        r_del = client.delete(f"/api/conversations/{sid}")
        assert r_del.status_code == 200
        assert r_del.json()["status"] == "deleted"

        # Deleting web:local should clear messages instead of failing
        r_del_def = client.delete("/api/conversations/web:local")
        assert r_del_def.status_code == 200
        assert r_del_def.json()["status"] == "deleted"

        # Repo Git panel endpoint responds cleanly
        r_git = client.get("/api/repo/git")
        assert r_git.status_code == 200
        assert "git_initialized" in r_git.json()
    finally:
        container.db.close()
