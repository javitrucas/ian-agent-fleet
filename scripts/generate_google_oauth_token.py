"""One-time Windows OAuth helper to generate `data/google_token.json` for Gmail & user Google APIs.

Run locally on Windows (where a browser is available):
    .\\.venv\\Scripts\\python.exe scripts\\generate_google_oauth_token.py

Then upload the generated token to the VPS:
    scp data/google_token.json root@5.222.107.148:/opt/ian-agent-fleet/data/google_token.json
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

# Allow Google OAuth to complete cleanly if optional scopes are unchecked or reordered.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

from google_auth_oauthlib.flow import InstalledAppFlow

DEFAULT_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate OAuth2 user token (`google_token.json`) for headless VPS use.")
    parser.add_argument(
        "--client-secret",
        default="credentials/client_secret.json",
        help="Path to desktop OAuth client secret JSON.",
    )
    parser.add_argument(
        "--output",
        default="data/google_token.json",
        help="Output path for the authorized user token JSON.",
    )
    parser.add_argument(
        "--scopes",
        nargs="+",
        default=DEFAULT_SCOPES,
        help="OAuth scopes to request.",
    )
    args = parser.parse_args()

    secret_path = Path(args.client_secret)
    if not secret_path.exists():
        raise FileNotFoundError(
            f"No se encontró el archivo cliente OAuth en '{secret_path}'. "
            "Descárgalo desde Google Cloud Console y guárdalo ahí."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(secret_path), scopes=list(args.scopes))
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(creds.to_json(), encoding="utf-8")

    granted = list(getattr(creds, "scopes", None) or [])
    print(f"\n[OK] Token OAuth guardado en: {out_path.resolve()}")
    print(f"Scopes autorizados: {granted}")
    if "https://www.googleapis.com/auth/gmail.send" not in granted:
        print("[AVISO] No marcaste 'gmail.send'; Claudia podrá leer/buscar correos pero no enviarlos.")
    print("Súbelo a tu VPS con:")
    print(f"  scp {out_path.as_posix()} root@5.222.107.148:/opt/ian-agent-fleet/data/google_token.json")


if __name__ == "__main__":
    main()
