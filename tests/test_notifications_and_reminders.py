"""Tests for unified reminders, personal calendar sync, Web Inbox, and proactive Telegram notifications."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from src.core.database import Database
from src.core.notifications import REMINDERS_NOTE_PATH, ReminderNotificationService
from src.tools.calendar_api import CalendarService
from src.tools.obsidian import ObsidianVaultService


def test_reminder_creates_obsidian_calendar_and_dispatches_once(tmp_path: Path) -> None:
    db = Database(tmp_path / "demo.db")
    vault = ObsidianVaultService(vault_path=tmp_path / "vault_demo", db=db)
    vault.initialize_vault()
    calendar = CalendarService(
        use_mock=True,
        db=db,
        data_dir=tmp_path,
        credentials_path=tmp_path / "creds.json",
        token_path=tmp_path / "token.json",
        timezone_name="Europe/Madrid",
    )
    svc = ReminderNotificationService(
        db=db,
        vault_service=vault,
        calendar_service=calendar,
        timezone_name="Europe/Madrid",
    )

    try:
        tz = ZoneInfo("Europe/Madrid")
        due_soon = (datetime.now(tz) + timedelta(minutes=5)).isoformat()

        created = svc.create_reminder(
            title="Llamar al dentista",
            due_at=due_soon,
            notes="Pedir revisión anual",
            sync_to_personal_calendar=True,
            notify_before_minutes=15,
        )
        assert created["status"] == "created"
        assert created["calendar_synced"] is True
        rem_id = created["reminder"]["id"]

        # Mirror in Obsidian exists with checkbox
        obs_note = vault.read_note(REMINDERS_NOTE_PATH)
        assert obs_note["status"] == "ok"
        assert "- [ ] **Llamar al dentista**" in obs_note["content"]

        # Calendar contains the synced reminder on Principal calendar
        cal_listed = calendar.list_events(
            start_iso=(datetime.now(tz) - timedelta(hours=1)).isoformat(),
            end_iso=(datetime.now(tz) + timedelta(hours=2)).isoformat(),
        )
        assert any("🔔 Llamar al dentista" in ev["title"] for ev in cal_listed["events"])

        # Dispatch sends proactive Telegram + populates Web Inbox (idempotently)
        sent_telegram: list[str] = []
        res1 = asyncio.run(svc.check_and_dispatch_due_items(telegram_send_fn=sent_telegram.append))
        assert res1["dispatched_count"] >= 1
        assert any("Llamar al dentista" in msg for msg in sent_telegram)

        inbox = db.list_notifications()
        assert inbox["unread_count"] >= 1
        assert any("Llamar al dentista" in n["title"] for n in inbox["notifications"])

        # Second check does NOT re-send the same reminder
        before_count = len(sent_telegram)
        asyncio.run(svc.check_and_dispatch_due_items(telegram_send_fn=sent_telegram.append))
        rem_rows = [n for n in db.list_notifications()["notifications"] if n["reminder_id"] == rem_id]
        assert len(rem_rows) == 1
        assert not any("Llamar al dentista" in msg for msg in sent_telegram[before_count:])

        # Completing ticks Obsidian checkbox and SQLite status
        completed = svc.complete_reminder(str(rem_id))
        assert completed["status"] == "completed"
        assert completed["reminder"]["status"] == "done"
        obs_after = vault.read_note(REMINDERS_NOTE_PATH)
        assert "- [x] **Llamar al dentista**" in obs_after["content"]
    finally:
        db.close()
