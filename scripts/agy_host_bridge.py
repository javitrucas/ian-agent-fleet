"""Host-side HTTP bridge allowing containerized agents to invoke the unmodified official `agy` CLI.

This strictly follows Section 6 of the Google Antigravity Additional Terms: it never reads,
extracts, or copies OAuth tokens. Instead, it runs the official `agy` binary installed on the host
using the host user's own authenticated session (`agy -p ... --output-format json`).
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

_USAGE_CACHE_LOCK = threading.Lock()
_USAGE_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_ISOLATED_CWD_DIR: str | None = None
_MAX_IMAGE_BYTES = 6 * 1024 * 1024
_LEVEL_SUFFIXES = ("-xhigh", "-high", "-medium", "-low")


def _get_isolated_cwd() -> str:
    """Return a reusable empty working directory so non-code agents avoid repo workspace token bloat."""
    global _ISOLATED_CWD_DIR
    if _ISOLATED_CWD_DIR and Path(_ISOLATED_CWD_DIR).exists():
        return _ISOLATED_CWD_DIR
    target = Path(tempfile.gettempdir()) / "agy_isolated_cwd"
    target.mkdir(parents=True, exist_ok=True)
    _ISOLATED_CWD_DIR = str(target)
    return _ISOLATED_CWD_DIR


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
    use_repo_cwd: bool = False,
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
    clean_effort = (effort or "").strip().lower()
    has_level_suffix = any(resolved_model.lower().endswith(sfx) for sfx in _LEVEL_SUFFIXES)

    # `agy` CLI rejects `--model <model>-<level> --effort none` or conflicting levels.
    if has_level_suffix and clean_effort in {"low", "medium", "high", "xhigh"}:
        for sfx in _LEVEL_SUFFIXES:
            if resolved_model.lower().endswith(sfx):
                resolved_model = resolved_model[: -len(sfx)] + f"-{clean_effort}"
                break
        clean_effort = ""
    elif has_level_suffix and clean_effort in {"none", "auto", "max"}:
        clean_effort = ""

    cmd: list[str] = [agy_bin, "-p", prompt, "--output-format", "json", "--disable-slash-commands"]
    if resolved_model:
        cmd.extend(["--model", resolved_model])
    if clean_effort:
        cmd.extend(["--effort", clean_effort])

    if cwd and Path(cwd).exists():
        work_dir = cwd
    elif use_repo_cwd:
        work_dir = str(Path(__file__).resolve().parent.parent)
    else:
        work_dir = _get_isolated_cwd()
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


def execute_agy_image_prompt(*, image_b64: str, **kwargs: Any) -> dict[str, Any]:
    """Run a prompt next to `./imagen.jpg` in a private directory that is deleted afterwards."""
    try:
        image = base64.b64decode(image_b64, validate=True)
    except (binascii.Error, ValueError):
        image = b""
    if not image.startswith(b"\xff\xd8\xff") or len(image) > _MAX_IMAGE_BYTES:
        return {"status": "error", "error_code": "bad_image", "message": "La imagen debe ser un JPEG de hasta 6 MB."}
    with tempfile.TemporaryDirectory(prefix="agy_image_") as work_dir:
        (Path(work_dir) / "imagen.jpg").write_bytes(image)
        return execute_agy_prompt(**{**kwargs, "cwd": work_dir, "use_repo_cwd": False})


def _parse_agy_usage(stdout_text: str) -> dict[str, Any]:
    """Parse `agy usage --json` output into normalized % remaining/used buckets."""
    raw = (stdout_text or "").strip()
    parsed: dict[str, Any] = {}
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {}

    groups_raw = (((parsed.get("command") or {}).get("data") or {}).get("groups")) or []
    groups_out: list[dict[str, Any]] = []
    for grp in groups_raw:
        if not isinstance(grp, dict):
            continue
        buckets_out: list[dict[str, Any]] = []
        for b in grp.get("buckets") or []:
            if not isinstance(b, dict):
                continue
            rem_frac = b.get("remaining_fraction")
            try:
                rem_pct = round(max(0.0, min(1.0, float(rem_frac))) * 100.0, 1)
            except (TypeError, ValueError):
                rem_pct = 0.0
            buckets_out.append(
                {
                    "id": str(b.get("id") or ""),
                    "name": str(b.get("name") or ""),
                    "window": str(b.get("window") or ""),
                    "remaining_pct": rem_pct,
                    "disabled": b.get("disabled") is True,
                    "used_pct": round(max(0.0, 100.0 - rem_pct), 1),
                    "reset_time": str(b.get("reset_time") or ""),
                    "description": str(b.get("description") or ""),
                }
            )
        groups_out.append(
            {
                "name": str(grp.get("name") or "Quota"),
                "description": str(grp.get("description") or ""),
                "buckets": buckets_out,
            }
        )

    return {
        "status": "ok" if groups_out else "empty",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "description": str((((parsed.get("command") or {}).get("data") or {}).get("description")) or ""),
        "groups": groups_out,
        "raw_summary": str(parsed.get("response") or "")[:600],
    }


def get_agy_usage(force_refresh: bool = False, cache_ttl_sec: float = 20.0) -> dict[str, Any]:
    """Query `agy usage --json` with a short thread-safe TTL cache."""
    now = time.monotonic()
    with _USAGE_CACHE_LOCK:
        cached = _USAGE_CACHE["data"]
        if not force_refresh and cached is not None and (now - float(_USAGE_CACHE["ts"])) < cache_ttl_sec:
            return cached

    agy_bin = resolve_agy_binary()
    if not agy_bin:
        return {"status": "agy_missing", "groups": [], "message": "`agy` no está instalado en el host."}

    try:
        proc = subprocess.run(
            [agy_bin, "usage", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except Exception as exc:
        return {"status": "error", "groups": [], "message": str(exc)}

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return {"status": "error", "groups": [], "message": err[:400]}

    result = _parse_agy_usage(proc.stdout)
    with _USAGE_CACHE_LOCK:
        _USAGE_CACHE["ts"] = time.monotonic()
        _USAGE_CACHE["data"] = result
    return result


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
            path_only, _, query_str = self.path.partition("?")
            if path_only == "/health":
                agy_bin = resolve_agy_binary()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok" if agy_bin else "agy_missing",
                        "agy_installed": bool(agy_bin),
                        "images": True,
                        "agy_path": agy_bin,
                        "message": (
                            f"Antigravity CLI lista ({agy_bin})"
                            if agy_bin
                            else "Puente activo, falta instalar `agy` en Windows y hacer login una vez."
                        ),
                    },
                )
                return
            if path_only == "/usage":
                if not self._authorized():
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"status": "error", "message": "Invalid bridge token"})
                    return
                force = "refresh=1" in query_str or "refresh=true" in query_str.lower()
                self._send_json(HTTPStatus.OK, get_agy_usage(force_refresh=force))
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

            use_repo_cwd = bool(req.get("use_repo_cwd", False))
            explicit_cwd = str(req.get("cwd") or "")
            chosen_cwd = explicit_cwd or (default_cwd if use_repo_cwd else None)
            image_b64 = str(req.get("image_b64") or "")
            run = partial(execute_agy_image_prompt, image_b64=image_b64) if image_b64 else execute_agy_prompt
            result = run(
                prompt=prompt,
                model=str(req.get("model") or ""),
                effort=str(req.get("effort") or "low"),
                cwd=chosen_cwd,
                use_repo_cwd=use_repo_cwd,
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
