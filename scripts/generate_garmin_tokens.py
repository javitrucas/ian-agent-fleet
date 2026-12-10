"""One-time interactive Garmin Connect login helper to save `data/garmin_tokens` for VPS use.

Run locally on Windows (avoids Cloudflare datacenter IP blocks):
    .\\.venv\\Scripts\\python.exe scripts\\generate_garmin_tokens.py

Then upload the token directory to the VPS:
    scp -r data/garmin_tokens root@5.222.107.148:/opt/ian-agent-fleet/data/
"""

from __future__ import annotations

import argparse
import getpass
from pathlib import Path

from garminconnect import Garmin


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate persistent Garmin Connect session tokens.")
    parser.add_argument(
        "--output",
        default="data/garmin_tokens",
        help="Directory where Garmin tokens will be stored.",
    )
    parser.add_argument("--email", default="", help="Garmin Connect account email.")
    parser.add_argument("--is-cn", action="store_true", help="Set only for garmin.cn accounts.")
    args = parser.parse_args()

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)

    email = args.email.strip() or input("Email de Garmin Connect: ").strip()
    password = getpass.getpass("Contraseña de Garmin Connect (oculta): ")
    if not email or not password:
        raise SystemExit("Email y contraseña obligatorios.")

    def _prompt_mfa() -> str:
        return input("Código MFA / 2FA de Garmin (recibido por email/SMS): ").strip()

    client = Garmin(
        email=email,
        password=password,
        is_cn=bool(args.is_cn),
        prompt_mfa=_prompt_mfa,
    )
    client.login(str(out_dir))
    full_name = client.get_full_name()
    print(f"\n[OK] Conectado a Garmin Connect como: {full_name}")
    print(f"Tokens guardados en: {out_dir.resolve()}")
    print("\nSúbelo a tu VPS con:")
    print(f"  scp -r {out_dir.as_posix()} root@5.222.107.148:/opt/ian-agent-fleet/data/")


if __name__ == "__main__":
    main()
