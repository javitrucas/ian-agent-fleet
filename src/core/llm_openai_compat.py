"""Zero-dependency OpenAI-compatible REST client (Groq / OpenRouter) implementing `LLMClient`."""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.request
import uuid
from typing import Any, Callable

from src.core.interfaces import LLMTurnResult, ToolCallRequest, ToolSpec

logger = logging.getLogger(__name__)


class ProviderHTTPError(RuntimeError):
    """Structured HTTP error carrying status code and optional retry-after hints."""

    def __init__(self, status_code: int, message: str, retry_after_sec: float | None = None) -> None:
        super().__init__(f"{status_code} {message}")
        self.status_code = status_code
        self.retry_after_sec = retry_after_sec


def _sanitize_schema_for_openai(schema: dict[str, Any]) -> dict[str, Any]:
    """Ensure tool parameter schema is valid OpenAI JSON Schema (strip empty enums)."""
    out: dict[str, Any] = {}
    for k, v in (schema or {}).items():
        if k == "enum" and isinstance(v, list):
            clean_enum = [x for x in v if str(x) != ""]
            if clean_enum:
                out[k] = clean_enum
        elif k == "properties" and isinstance(v, dict):
            out[k] = {pk: _sanitize_schema_for_openai(pv) for pk, pv in v.items()}
        elif k == "items" and isinstance(v, dict):
            out[k] = _sanitize_schema_for_openai(v)
        else:
            out[k] = v
    if "type" not in out:
        out["type"] = "object"
    if out.get("type") == "object" and "properties" not in out:
        out["properties"] = {}
    return out


def _convert_history_to_openai_messages(
    *,
    system_instruction: str,
    messages: list[Any],
) -> list[dict[str, Any]]:
    """Convert normalized dicts or `google.genai.types.Content` objects into OpenAI chat messages."""
    out: list[dict[str, Any]] = []
    if system_instruction and system_instruction.strip():
        out.append({"role": "system", "content": system_instruction.strip()})

    for msg in messages:
        # Native OpenAI dict already formatted
        if isinstance(msg, dict) and "role" in msg and "_tool_result" not in msg:
            role = str(msg["role"])
            if role == "model":
                role = "assistant"
            item: dict[str, Any] = {"role": role}
            if "content" in msg:
                item["content"] = msg["content"]
            elif "text" in msg:
                item["content"] = msg["text"]
            if msg.get("tool_calls"):
                item["tool_calls"] = msg["tool_calls"]
            if msg.get("tool_call_id"):
                item["tool_call_id"] = msg["tool_call_id"]
            if msg.get("name"):
                item["name"] = msg["name"]
            out.append(item)
            continue

        # Normalized portable message wrappers or google-genai types.Content
        if isinstance(msg, dict) and "_tool_result" in msg:
            tr = msg["_tool_result"]
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": tr.get("call_id") or tr.get("name") or "call_0",
                    "name": tr.get("name", "tool"),
                    "content": json.dumps(tr.get("result", {}), ensure_ascii=False),
                }
            )
            continue

        parts = getattr(msg, "parts", None)
        role_raw = str(getattr(msg, "role", "user") or "user")
        if parts is not None:
            role = "assistant" if role_raw == "model" else role_raw
            text_pieces: list[str] = []
            tool_calls: list[dict[str, Any]] = []
            tool_msgs: list[dict[str, Any]] = []

            for part in parts:
                if getattr(part, "thought", False):
                    continue
                if getattr(part, "text", None):
                    text_pieces.append(str(part.text))
                elif getattr(part, "function_call", None):
                    fc = part.function_call
                    cid = getattr(fc, "id", None) or f"call_{uuid.uuid4().hex[:10]}"
                    tool_calls.append(
                        {
                            "id": cid,
                            "type": "function",
                            "function": {
                                "name": str(fc.name),
                                "arguments": json.dumps(dict(fc.args or {}), ensure_ascii=False),
                            },
                        }
                    )
                elif getattr(part, "function_response", None):
                    fr = part.function_response
                    resp_obj = getattr(fr, "response", None) or {}
                    tool_msgs.append(
                        {
                            "role": "tool",
                            "tool_call_id": getattr(fr, "id", None) or str(fr.name),
                            "name": str(fr.name),
                            "content": json.dumps(resp_obj, ensure_ascii=False),
                        }
                    )

            if tool_msgs:
                out.extend(tool_msgs)
            else:
                assistant_or_user: dict[str, Any] = {
                    "role": role,
                    "content": "\n".join(text_pieces).strip() if text_pieces else ("" if tool_calls else "."),
                }
                if tool_calls:
                    assistant_or_user["tool_calls"] = tool_calls
                out.append(assistant_or_user)
            continue

        # Generic fallback
        text_val = getattr(msg, "text", None) or str(msg)
        out.append({"role": "user", "content": str(text_val)})

    return out


class OpenAICompatClient:
    """OpenAI-compatible REST LLM client (works with Groq, OpenRouter, or local gateways)."""

    def __init__(
        self,
        *,
        provider_name: str,
        api_key: str,
        base_url: str,
        timeout_sec: float = 25.0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.provider_name = provider_name
        self.api_key = (api_key or "").strip()
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = float(timeout_sec)
        self.extra_headers = dict(extra_headers or {})
        self._request_state = threading.local()

    @property
    def last_rate_headers(self) -> dict[str, str]:
        return getattr(self._request_state, "rate_headers", {})

    @last_rate_headers.setter
    def last_rate_headers(self, headers: dict[str, str]) -> None:
        self._request_state.rate_headers = headers

    def make_user_message(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": text}

    def make_model_message(self, text: str, raw_content: Any = None) -> Any:
        if isinstance(raw_content, dict) and raw_content.get("role"):
            return raw_content
        return {"role": "assistant", "content": text}

    def make_tool_result_message(
        self,
        tool_name: str,
        result: dict[str, Any],
        call_id: str | None = None,
    ) -> dict[str, Any]:
        return {
            "_tool_result": {
                "name": tool_name,
                "result": result,
                "call_id": call_id or tool_name,
            },
            "role": "tool",
            "name": tool_name,
            "tool_call_id": call_id or tool_name,
            "content": json.dumps(result, ensure_ascii=False),
        }

    def generate(
        self,
        *,
        model: str,
        system_instruction: str,
        messages: list[Any],
        tools: list[ToolSpec] | None = None,
        max_output_tokens: int = 1024,
        thinking_budget: int | None = 0,
        on_token: Callable[[str], None] | None = None,
    ) -> LLMTurnResult:
        if not self.api_key:
            raise ValueError(f"{self.provider_name} API key no configurada.")

        # Strip optional provider prefix like 'groq/' or 'openrouter/'
        api_model = model
        for prefix in ("groq/", "openrouter/"):
            if api_model.startswith(prefix):
                api_model = api_model[len(prefix) :]
                break

        payload: dict[str, Any] = {
            "model": api_model,
            "messages": _convert_history_to_openai_messages(
                system_instruction=system_instruction,
                messages=messages,
            ),
            "max_tokens": max(64, int(max_output_tokens)),
            "temperature": 0.3,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": _sanitize_schema_for_openai(t.parameters),
                    },
                }
                for t in tools
            ]
            payload["tool_choice"] = "auto"

        if on_token is not None:
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}  # sin esto el stream no trae tokens
            return self._generate_stream(payload=payload, on_token=on_token)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            **self.extra_headers,
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                raw_bytes = resp.read()
                self.last_rate_headers = {
                    k.lower(): v
                    for k, v in resp.headers.items()
                    if "ratelimit" in k.lower() or "retry-after" in k.lower()
                }
                data = json.loads(raw_bytes.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:450]
            retry_hdr = exc.headers.get("retry-after") if exc.headers else None
            retry_sec = None
            if retry_hdr:
                try:
                    retry_sec = float(retry_hdr)
                except ValueError:
                    retry_sec = None
            raise ProviderHTTPError(exc.code, err_body, retry_after_sec=retry_sec) from exc
        except urllib.error.URLError as exc:
            raise ProviderHTTPError(503, f"Network error talking to {self.provider_name}: {exc}") from exc

        choices = data.get("choices") or []
        msg = choices[0].get("message", {}) if choices else {}
        content_text = (msg.get("content") or "").strip()

        function_calls: list[ToolCallRequest] = []
        raw_tcs = msg.get("tool_calls") or []
        for tc in raw_tcs:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            function_calls.append(
                ToolCallRequest(
                    id=str(tc.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
                    name=str(fn.get("name") or ""),
                    args=parsed_args if isinstance(parsed_args, dict) else {},
                )
            )

        raw_msg = {"role": "assistant", "content": content_text}
        if raw_tcs:
            raw_msg["tool_calls"] = raw_tcs

        usage = data.get("usage") or {}
        return LLMTurnResult(
            text=content_text,
            function_calls=function_calls,
            raw_content=raw_msg,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
        )

    def _generate_stream(
        self,
        *,
        payload: dict[str, Any],
        on_token: Callable[[str], None],
    ) -> LLMTurnResult:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            **self.extra_headers,
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        content_chunks: list[str] = []
        tc_acc: dict[int, dict[str, str]] = {}
        in_tok = 0
        out_tok = 0
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                self.last_rate_headers = {
                    k.lower(): v
                    for k, v in resp.headers.items()
                    if "ratelimit" in k.lower() or "retry-after" in k.lower()
                }
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    u = chunk.get("usage") or {}
                    if u:
                        in_tok = int(u.get("prompt_tokens") or in_tok)
                        out_tok = int(u.get("completion_tokens") or out_tok)
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    text_part = delta.get("content")
                    if text_part:
                        content_chunks.append(text_part)
                        if not tc_acc:
                            on_token(text_part)
                    for tc in delta.get("tool_calls") or []:
                        idx = int(tc.get("index") or 0)
                        entry = tc_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            entry["id"] = str(tc["id"])
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            entry["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            entry["arguments"] += str(fn["arguments"])
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:450]
            retry_hdr = exc.headers.get("retry-after") if exc.headers else None
            retry_sec = None
            if retry_hdr:
                try:
                    retry_sec = float(retry_hdr)
                except ValueError:
                    retry_sec = None
            raise ProviderHTTPError(exc.code, err_body, retry_after_sec=retry_sec) from exc
        except urllib.error.URLError as exc:
            raise ProviderHTTPError(503, f"Network error talking to {self.provider_name}: {exc}") from exc

        content_text = "".join(content_chunks).strip()
        function_calls: list[ToolCallRequest] = []
        raw_tcs: list[dict[str, Any]] = []
        for idx in sorted(tc_acc.keys()):
            item = tc_acc[idx]
            cid = item["id"] or f"call_{uuid.uuid4().hex[:10]}"
            raw_args = item["arguments"] or "{}"
            try:
                parsed_args = json.loads(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            function_calls.append(
                ToolCallRequest(
                    id=cid,
                    name=item["name"],
                    args=parsed_args if isinstance(parsed_args, dict) else {},
                )
            )
            raw_tcs.append(
                {
                    "id": cid,
                    "type": "function",
                    "function": {"name": item["name"], "arguments": raw_args},
                }
            )
        raw_msg: dict[str, Any] = {"role": "assistant", "content": content_text}
        if raw_tcs:
            raw_msg["tool_calls"] = raw_tcs
        return LLMTurnResult(
            text=content_text,
            function_calls=function_calls,
            raw_content=raw_msg,
            input_tokens=in_tok,
            output_tokens=out_tok,
        )
