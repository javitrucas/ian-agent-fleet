"""Phase 3 tests: media staging inbox, WebP/OGG compression, attach_media_to_note & Web asset endpoints."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image

from src.config import Settings
from src.core.media_staging import MediaStagingService
from src.factory import build_app_container
from src.interfaces.web_api import create_web_app
from src.tools.obsidian import ObsidianVaultService


def _make_png_bytes(width: int = 1800, height: int = 1200) -> bytes:
    img = Image.new("RGB", (width, height), color=(232, 155, 72))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_media_staging_cap_and_ttl_cleanup(tmp_path: Path) -> None:
    staging = MediaStagingService(tmp_path / "staging", ttl_hours=24, max_per_session=5)
    ids: list[str] = []
    for idx in range(7):
        item = staging.stage_media(
            session_id="web:s1",
            raw_bytes=f"img-{idx}".encode(),
            kind="image",
            mime_type="image/png",
            original_name=f"foto_{idx}.png",
            ai_summary_or_transcript=f"Resumen {idx}",
        )
        ids.append(item.media_id)

    recent = staging.list_recent("web:s1")
    assert len(recent) == 5
    # Oldest 2 were evicted cleanly
    assert staging.get_media(ids[0]) is None
    assert staging.get_media(ids[1]) is None
    assert staging.get_media(ids[-1]) is not None
    assert "med_" in staging.format_prompt_context("web:s1")

    # Force expiration > 24h
    for mid in ids[2:]:
        if mid in staging._items:
            staging._items[mid].timestamp = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    removed = staging.cleanup_expired()
    assert removed >= 5
    assert staging.list_recent("web:s1") == []


def test_attach_media_to_note_webp_and_audio(tmp_path: Path, monkeypatch: Any) -> None:
    staging = MediaStagingService(tmp_path / "staging")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault", media_staging=staging)
    vault.initialize_vault()

    vault.create_note(
        folder="01_Proyectos",
        title="Arquitectura",
        content="Notas iniciales.\n\n## Pizarra\n\nEspacio para diagramas.",
        tags=["arquitectura"],
        force_new=True,
    )

    png_bytes = _make_png_bytes(1800, 1200)
    staged_img = staging.stage_media(
        session_id="web:default",
        raw_bytes=png_bytes,
        kind="image",
        mime_type="image/png",
        original_name="pizarra_arquitectura.png",
        ai_summary_or_transcript="Diagrama con fast-path router y cola SSE.",
    )

    res_img = vault.attach_media_to_note(
        note_path="01_Proyectos/Arquitectura.md",
        media_id=staged_img.media_id,
        caption="Pizarra arquitectura v2",
        section="Pizarra",
        include_analysis=True,
    )
    assert res_img["status"] == "attached"
    assert res_img["asset_filename"].endswith(".webp")
    saved_webp = tmp_path / "vault" / res_img["asset_path"]
    assert saved_webp.exists()
    with Image.open(saved_webp) as out_img:
        assert max(out_img.size) <= 1200

    note_after = vault.read_note("01_Proyectos/Arquitectura.md")["content"]
    assert f"![[{res_img['asset_filename']}]]" in note_after
    assert "> [!note]- Análisis visual" in note_after
    assert "Diagrama con fast-path router" in note_after

    # Safe asset resolution (both relative & bare filename, and block traversal)
    assert vault.resolve_asset_file(res_img["asset_path"]) == saved_webp.resolve()
    assert vault.resolve_asset_file(res_img["asset_filename"]) == saved_webp.resolve()
    try:
        vault.resolve_asset_file("../staging/secret.png")
        raise AssertionError("Expected ValueError for path traversal")
    except ValueError:
        pass

    # Audio attachment with mocked ffmpeg producing valid .ogg file
    staged_audio = staging.stage_media(
        session_id="web:default",
        raw_bytes=b"FAKE_WAV_BYTES",
        kind="audio",
        mime_type="audio/wav",
        original_name="idea_entrenamiento.wav",
        ai_summary_or_transcript="Recordar meter series de 400m los jueves.",
    )

    import subprocess as real_subprocess

    real_run = real_subprocess.run

    def fake_subprocess_run(cmd: list[str], **kwargs: Any) -> Any:
        if cmd and cmd[0] == "ffmpeg":
            out_path = Path(cmd[-1])
            out_path.write_bytes(b"OggS-compressed-opus")
            return type("Proc", (), {"returncode": 0, "stderr": "", "stdout": ""})()
        return real_run(cmd, **kwargs)

    monkeypatch.setattr("src.tools.obsidian.subprocess.run", fake_subprocess_run)

    res_aud = vault.attach_media_to_note(
        note_path="Gimnasio/Series",
        media_id=staged_audio.media_id,
        caption="Nota de audio jueves",
        include_analysis=True,
    )
    assert res_aud["status"] == "attached"
    assert res_aud["asset_filename"].endswith(".ogg")
    aud_note = vault.read_note(res_aud["note_path"])["content"]
    assert f"![[{res_aud['asset_filename']}]]" in aud_note
    assert "> [!note]- Transcripción" in aud_note


def test_web_upload_and_asset_endpoint(tmp_path: Path) -> None:
    settings = Settings(
        telegram_bot_token="test-token",
        telegram_allowed_user_id=12345,
        gemini_api_key="test-key",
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
        db_path=tmp_path / "fleet.db",
        vault_path=tmp_path / "vault",
        git_user_name="Agente Obsidian",
        git_user_email="agente@local.demo",
        log_level="INFO",
        repo_path=Path("."),
    )
    container = build_app_container(settings)
    app = create_web_app(container)
    client = TestClient(app)

    png_bytes = _make_png_bytes(800, 600)
    resp = client.post(
        "/api/chat/upload",
        data={"caption": "Ticket comida 24.50 euros", "session_id": "web:test-upload"},
        files={"file": ("ticket_comida.png", png_bytes, "image/png")},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "ok"
    assert payload["kind"] == "image"
    assert payload["media_id"].startswith("med_")
    assert payload["analysis"]

    attached = container.vault_service.attach_media_to_note(
        note_path="02_Areas/Finanzas.md",
        media_id=payload["media_id"],
        caption="Ticket comida",
    )
    asset_resp = client.get(f"/api/notes/asset/{attached['asset_filename']}")
    assert asset_resp.status_code == 200
    assert asset_resp.headers["content-type"].startswith("image/webp")

    bad_resp = client.get("/api/notes/asset/..%2Ffleet.db")
    assert bad_resp.status_code in {400, 404}
