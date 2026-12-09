"""Host-side HTTP bridge allowing containerized agents to invoke the unmodified official `agy` CLI.

This strictly follows Section 6 of the Google Antigravity Additional Terms: it never reads,
extracts, or copies OAuth tokens. Instead, it runs the official `agy` binary installed on the host
using the host user's own authenticated session (`agy -p ... --output-format json`).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


def resolve_agy_binary() -> str | None:
    """Locate the official `agy` CLI executable on Windows/macOS/Linux."""
    explicit = os.getenv("AGY_CLI_BIN", "").strip()
    if explicit and Path(explicit).exists():
        return explicit

    found = shutil.which("agy")
    if found:
        return found

    if os.name == "nt":
        local_app = os.getenv("LOCALAPPDATA", "")
        user_profile = os.getenv("USERPROFILE", "")
        candidates = [
            Path(local_app) / "agy" / "bin" / "agy.exe",
            Path(local_app) / "agy" / "bin" / "agy.cmd",
            Path(user_profile) / "AppData" / "Local" / "agy" / "bin" / "agy.exe",
            Path(user_profile) / "AppData" / "Local" / "agy" / "bin" / "agy.cmd",
        ]
        for cand in candidates:
            if cand.exists():
                return str(cand)
    else:
        for cand in (
            Path.home() / ".local" / "bin" / "agy",
            Path("/usr/local/bin/agy"),
        ):
            if cand.exists():
                return str(cand)
    return None


def _parse_agy_output(stdout_text: str) -> tuple[str, int, int]:
    """Parse JSON or plain text output produced by `agy -p ... --output-format json`."""
    raw = (stdout_text or "").strip()
    if not raw:
        return "", 0, 0

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Handle occasional NDJSON lines by picking the last JSON object or falling back to raw text
        for line in reversed(raw.splitlines()):
            line_s = line.strip()
            if not line_s.startswith("{"):
                continue
            try:
                data = json.loads(line_s)
                break
            except json.JSONDecodeError:
                continue
        else:
            return raw, 0, 0

    if isinstance(data, str):
        return data.strip(), 0, 0
    if not isinstance(data, dict):
        return raw, 0, 0

    reply = ""
    for key in ("result", "response", "reply", "text", "message", "output", "content"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            reply = val.strip()
            break

    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    in_tok = int(usage.get("input_tokens") or data.get("input_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or data.get("output_tokens") or 0)
    return reply or raw, in_tok, out_tok


_MODEL_ALIASES: dict[str, str] = {
    "gemini-4-carbon": "gemini-4-carbon-low",
    "gemini-4-neon": "gemini-4-neon-low",
    "gemini-4-hydrogen": "gemini-4-hydrogen-low",
}


def execute_agy_prompt(
    *,
    prompt: str,
    model: str = "",
    effort: str = "low",
    cwd: str | None = None,
    timeout_sec: int = 180,
) -> dict[str, Any]:
    """Invoke the official `agy` CLI in headless print mode (`agy -p`) and return structured JSON."""
    agy_bin = resolve_agy_binary()
    if not agy_bin:
        return {
            "status": "error",
            "error_code": "agy_not_installed",
            "message": (
                "La CLI oficial `agy` no está instalada en este equipo. "
                "Instálala en PowerShell con: irm https://antigravity.google/cli/install.ps1 | iex "
                "y ejecuta `agy` una vez para iniciar sesión con tu cuenta Google AI Pro."
            ),
        }

    resolved_model = _MODEL_ALIASES.get(model.strip().lower(), model.strip())
    cmd: list[str] = [agy_bin, "-p", prompt, "--output-format", "json", "--disable-slash-commands"]
    if resolved_model:
        cmd.extend(["--model", resolved_model])
    if effort.strip():
        cmd.extend(["--effort", effort.strip()])

    work_dir = cwd if (cwd and Path(cwd).exists()) else str(Path(__file__).resolve().parent.parent)
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            cwd=work_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(15, int(timeout_sec)),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "status": "error",
            "error_code": "timeout",
            "message": f"`agy -p` superó el tiempo límite de {timeout_sec}s.",
        }
    except OSError as exc:
        return {
            "status": "error",
            "error_code": "os_error",
            "message": f"No se pudo lanzar `agy`: {exc}",
        }

    duration_ms = round((time.perf_counter() - t0) * 1000)
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        return {
            "status": "error",
            "error_code": "agy_cli_error",
            "message": err_msg[:1200],
            "duration_ms": duration_ms,
        }

    reply, in_tok, out_tok = _parse_agy_output(proc.stdout)
    return {
        "status": "ok",
        "reply": reply,
        "model": model.strip() or "default",
        "duration_ms": duration_ms,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
    }


def make_handler(bridge_token: str = "", default_cwd: str | None = None):
    """Build an HTTP handler bound to optional bearer token and workspace cwd."""

    class AgyBridgeHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            if not bridge_token:
                return True
            return self.headers.get("X-Bridge-Token", "") == bridge_token

        def log_message(self, format: str, *args: Any) -> None:
            return  # keep console clean

        def do_GET(self) -> None:
            if self.path == "/health":
                agy_bin = resolve_agy_binary()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok" if agy_bin else "agy_missing",
                        "agy_installed": bool(agy_bin),
                        "agy_path": agy_bin,
                        "message": (
                            f"Antigravity CLI lista ({agy_bin})"
                            if agy_bin
                            else "Puente activo, falta instalar `agy` en Windows y hacer login una vez."
                        ),
                    },
                )
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"status": "error", "message": "Not found"})

        def do_POST(self) -> None:
            if self.path != "/run":
                self._send_json(HTTPStatus.NOT_FOUND, {"status": "error", "message": "Not found"})
                return
            if not self._authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"status": "error", "message": "Invalid bridge token"})
                return

            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                req = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"status": "error", "message": "Invalid JSON body"})
                return

            prompt = str(req.get("prompt") or "").strip()
            if not prompt:
                self._send_json(HTTPStatus.BAD_REQUEST, {"status": "error", "message": "prompt is required"})
                return

            result = execute_agy_prompt(
                prompt=prompt,
                model=str(req.get("model") or ""),
                effort=str(req.get("effort") or "low"),
                cwd=str(req.get("cwd") or "") or default_cwd,
                timeout_sec=int(req.get("timeout_sec") or 180),
            )
            status_code = HTTPStatus.OK if result.get("status") == "ok" else HTTPStatus.BAD_GATEWAY
            self._send_json(status_code, result)

    return AgyBridgeHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="Antigravity CLI Host Bridge for Docker agents.")
    parser.add_argument("--host", default=os.getenv("AGY_BRIDGE_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.getenv("AGY_BRIDGE_PORT", "8765")))
    args = parser.parse_args()

    token = os.getenv("AGY_BRIDGE_TOKEN", "").strip()
    repo_root = str(Path(__file__).resolve().parent.parent)
    agy_bin = resolve_agy_binary()
    print(f"[agy-bridge] Escuchando en http://{args.host}:{args.port} | agy={'OK (' + agy_bin + ')' if agy_bin else 'NO INSTALADA'}")
    server = ThreadingHTTPServer((args.host, args.port), make_handler(bridge_token=token, default_cwd=repo_root))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[agy-bridge] Detenido.")
        server.server_close()


if __name__ == "__main__":
    main()
