"""Shared Google API authentication helper (Service Account or OAuth user token)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Sequence

from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials


def load_google_credentials(
    credentials_path: Path,
    token_path: Path,
    scopes: Sequence[str],
):
    """Load Service Account or OAuth2 user credentials strictly scoped to `scopes`."""
    if not credentials_path.exists():
        raise FileNotFoundError(
            f"No se encontró el archivo de credenciales de Google en '{credentials_path}'. "
            "Coloca tus credenciales en ./credentials/ o activa USE_MOCK_GOOGLE=true."
        )

    raw = json.loads(credentials_path.read_text(encoding="utf-8"))
    if raw.get("type") == "service_account":
        return service_account.Credentials.from_service_account_file(
            str(credentials_path),
            scopes=list(scopes),
        )

    # OAuth2 token flow (token_path must already exist or be refreshed inside headless container)
    creds: Credentials | None = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), scopes=list(scopes))

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        return creds

    if creds and creds.valid:
        return creds

    raise RuntimeError(
        f"Las credenciales OAuth requieren un token válido en '{token_path}'. "
        "Para entornos headless con Docker/Podman se recomienda usar una Service Account "
        "o generar primero el token OAuth y montarlo en ./data/google_token.json."
    )
