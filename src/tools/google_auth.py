"""Shared Google API authentication helper (Service Account or OAuth user token)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Sequence

from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials


def _load_or_refresh_oauth_token(token_path: Path, scopes: Sequence[str]) -> Credentials:
    """Load an existing OAuth2 user token from `token_path` and refresh it when expired."""
    creds: Credentials | None = None
    if token_path.exists():
        eff_scopes = list(scopes)
        try:
            raw_tok = json.loads(token_path.read_text(encoding="utf-8"))
            granted = raw_tok.get("scopes") if isinstance(raw_tok, dict) else None
            if isinstance(granted, list) and granted:
                inter = [s for s in eff_scopes if s in granted]
                if inter:
                    eff_scopes = inter
        except Exception:
            pass
        creds = Credentials.from_authorized_user_file(str(token_path), scopes=eff_scopes)

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        return creds

    if creds and creds.valid:
        return creds

    raise RuntimeError(
        f"Las credenciales OAuth requieren un token válido en '{token_path}'. "
        "Genera el token en local con `python scripts/generate_google_oauth_token.py` "
        "y súbelo a ./data/google_token.json."
    )


def load_oauth_user_credentials(
    client_secret_path: Path,
    token_path: Path,
    scopes: Sequence[str],
) -> Credentials:
    """Load user-level OAuth2 credentials (for Gmail and personal Google APIs)."""
    if not client_secret_path.exists() and not token_path.exists():
        raise FileNotFoundError(
            f"No se encontró ni '{client_secret_path}' ni el token '{token_path}' para OAuth de usuario."
        )
    return _load_or_refresh_oauth_token(token_path, scopes)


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

    return _load_or_refresh_oauth_token(token_path, scopes)
