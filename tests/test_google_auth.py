"""Unit tests for Google Service Account and OAuth2 user token helpers."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.tools.google_auth import load_google_credentials, load_oauth_user_credentials


def test_load_oauth_user_credentials_missing_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_oauth_user_credentials(
            tmp_path / "client_secret.json",
            tmp_path / "google_token.json",
            ["https://www.googleapis.com/auth/gmail.readonly"],
        )


def test_load_oauth_user_credentials_refreshes_expired_token(monkeypatch, tmp_path: Path) -> None:
    secret_file = tmp_path / "client_secret.json"
    token_file = tmp_path / "google_token.json"
    secret_file.write_text("{}", encoding="utf-8")
    token_file.write_text('{"token": "old"}', encoding="utf-8")

    refreshed = {"called": False}

    class _FakeCreds:
        expired = True
        valid = False
        refresh_token = "refresh-123"

        def refresh(self, req) -> None:
            refreshed["called"] = True
            self.expired = False
            self.valid = True

        def to_json(self) -> str:
            return json.dumps({"token": "new-fresh-token", "refresh_token": "refresh-123"})

    monkeypatch.setattr(
        "src.tools.google_auth.Credentials.from_authorized_user_file",
        lambda path, scopes=None: _FakeCreds(),
    )

    creds = load_oauth_user_credentials(
        secret_file,
        token_file,
        ["https://www.googleapis.com/auth/gmail.readonly"],
    )
    assert refreshed["called"] is True
    assert creds.valid is True
    assert "new-fresh-token" in token_file.read_text(encoding="utf-8")


def test_load_google_credentials_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_google_credentials(tmp_path / "missing.json", tmp_path / "tok.json", ["scope"])
