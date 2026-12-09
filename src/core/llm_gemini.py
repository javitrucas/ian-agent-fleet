"""Official Google GenAI SDK (`google-genai`) adapter with strict cost guardrails."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from src.core.embeddings import local_semantic_vector
from src.core.interfaces import LLMTurnResult, ToolCallRequest, ToolSpec

logger = logging.getLogger(__name__)

_TYPE_MAP: dict[str, types.Type] = {
    "string": types.Type.STRING,
    "integer": types.Type.INTEGER,
    "number": types.Type.NUMBER,
    "boolean": types.Type.BOOLEAN,
    "array": types.Type.ARRAY,
    "object": types.Type.OBJECT,
}


def _json_schema_to_genai(schema: dict[str, Any]) -> types.Schema:
    """Convert a JSON Schema dict into a `google.genai.types.Schema`."""
    schema_type = _TYPE_MAP.get(str(schema.get("type", "string")).lower(), types.Type.STRING)
    kwargs: dict[str, Any] = {"type": schema_type}

    if "description" in schema:
        kwargs["description"] = schema["description"]
    if "enum" in schema:
        clean_enum = [v for v in schema["enum"] if str(v) != ""]
        if clean_enum:
            kwargs["enum"] = clean_enum
    if schema_type == types.Type.OBJECT:
        props = schema.get("properties", {})
        kwargs["properties"] = {k: _json_schema_to_genai(v) for k, v in props.items()}
        if "required" in schema:
            kwargs["required"] = list(schema["required"])
    elif schema_type == types.Type.ARRAY and "items" in schema:
        kwargs["items"] = _json_schema_to_genai(schema["items"])

    return types.Schema(**kwargs)


def _to_genai_tools(tools: list[ToolSpec] | None) -> list[types.Tool] | None:
    if not tools:
        return None
    declarations = [
        types.FunctionDeclaration(
            name=t.name,
            description=t.description,
            parameters=_json_schema_to_genai(t.parameters),
        )
        for t in tools
    ]
    return [types.Tool(function_declarations=declarations)]


class GoogleGenAIClient:
    """LLMClient implementation backed by `google-genai` and `GEMINI_API_KEY`."""

    def __init__(self, api_key: str) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY no puede estar vacío al inicializar GoogleGenAIClient.")
        self._client = genai.Client(api_key=api_key)
        self._preferred_embed_model: str | None = None

    def make_user_message(self, text: str) -> types.Content:
        return types.Content(role="user", parts=[types.Part.from_text(text=text)])

    def make_model_message(self, text: str, raw_content: Any = None) -> types.Content:
        if isinstance(raw_content, types.Content):
            return raw_content
        return types.Content(role="model", parts=[types.Part.from_text(text=text)])

    def make_tool_results_message(
        self,
        calls: list[ToolCallRequest],
        results: list[dict[str, Any]],
    ) -> types.Content:
        parts = [
            types.Part.from_function_response(name=call.name, response=result)
            for call, result in zip(calls, results, strict=True)
        ]
        return types.Content(role="tool", parts=parts)

    def generate(
        self,
        *,
        model: str,
        system_instruction: str,
        messages: list[Any],
        tools: list[ToolSpec] | None = None,
        max_output_tokens: int = 1024,
        thinking_budget: int | None = 0,
    ) -> LLMTurnResult:
        genai_tools = _to_genai_tools(tools)

        config_kwargs: dict[str, Any] = {
            "system_instruction": system_instruction,
            "max_output_tokens": max_output_tokens,
            "temperature": 0.2,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
        }
        if genai_tools:
            config_kwargs["tools"] = genai_tools
            config_kwargs["tool_config"] = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="AUTO")
            )
        if thinking_budget is not None:
            config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=thinking_budget)

        fallback_model = "gemini-flash-lite-latest" if model != "gemini-flash-lite-latest" else "gemini-3-flash-preview"
        response = self._call_with_resilience(model=model, fallback_model=fallback_model, messages=messages, config_kwargs=config_kwargs)

        candidate = response.candidates[0] if getattr(response, "candidates", None) else None
        raw_content = candidate.content if candidate else None

        function_calls: list[ToolCallRequest] = []
        text_chunks: list[str] = []

        if raw_content and getattr(raw_content, "parts", None):
            for part in raw_content.parts:
                if getattr(part, "function_call", None):
                    fc = part.function_call
                    function_calls.append(
                        ToolCallRequest(
                            id=getattr(fc, "id", None) or str(uuid.uuid4()),
                            name=fc.name,
                            args=dict(fc.args or {}),
                        )
                    )
                elif getattr(part, "text", None):
                    text_chunks.append(part.text)

        usage = getattr(response, "usage_metadata", None)
        input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
        finish_reason = str(getattr(candidate, "finish_reason", "") or "")
        if "MAX_TOKENS" in finish_reason.upper():
            logger.warning(
                "Respuesta de %s alcanzo MAX_TOKENS (in=%d, out=%d, function_calls=%d).",
                model,
                input_tokens,
                output_tokens,
                len(function_calls),
            )

        return LLMTurnResult(
            text="\n".join(text_chunks).strip(),
            function_calls=function_calls,
            raw_content=raw_content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        mime_type: str = "audio/ogg",
        model: str = "gemini-3.1-flash-lite",
    ) -> str:
        """Transcribe audio bytes natively using Gemini Flash-Lite (with 503 fallback)."""
        fallback_model = "gemini-flash-lite-latest" if model != "gemini-flash-lite-latest" else "gemini-3-flash-preview"
        prompt = (
            "Transcribe literalmente lo que dice la persona en este audio en su idioma original "
            "(habitualmente español). Devuelve ÚNICAMENTE la transcripción exacta, sin comillas ni explicaciones. "
            "Si el audio no contiene voz inteligible o está en silencio, responde exactamente: [SIN_VOZ]"
        )
        contents = [
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=prompt),
                    types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                ],
            )
        ]
        config_kwargs: dict[str, Any] = {
            "max_output_tokens": 512,
            "temperature": 0.0,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
            "thinking_config": types.ThinkingConfig(thinking_budget=0),
        }
        response = self._call_with_resilience(
            model=model,
            fallback_model=fallback_model,
            messages=contents,
            config_kwargs=config_kwargs,
        )
        return (getattr(response, "text", None) or "").strip()

    def _call_with_resilience(
        self,
        *,
        model: str,
        fallback_model: str,
        messages: list[Any],
        config_kwargs: dict[str, Any],
    ) -> Any:
        """Execute generate_content with thinking_config fallback and transient 503/429 resilience."""
        attempts = [
            (model, 0.0),
            (fallback_model, 0.3),
            ("gemini-3-flash-preview" if fallback_model != "gemini-3-flash-preview" else "gemini-flash-latest", 0.4),
        ]
        last_exc: Exception | None = None
        for target_model, delay in attempts:
            if delay > 0:
                time.sleep(delay)
            try:
                return self._client.models.generate_content(
                    model=target_model,
                    contents=messages,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
            except genai_errors.ServerError as exc:
                last_exc = exc
                logger.warning("Error transitorio del modelo %s (%s); reintentando...", target_model, exc)
                continue
            except Exception as exc:
                if "thinking" in str(exc).lower() and "thinking_config" in config_kwargs:
                    logger.warning("Modelo %s no aceptó thinking_config; reintentando sin él.", target_model)
                    config_kwargs.pop("thinking_config", None)
                    return self._client.models.generate_content(
                        model=target_model,
                        contents=messages,
                        config=types.GenerateContentConfig(**config_kwargs),
                    )
                if "503" in str(exc) or "UNAVAILABLE" in str(exc) or "429" in str(exc):
                    last_exc = exc
                    logger.warning("Modelo %s ocupado (%s); probando fallback...", target_model, exc)
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def embed_text(self, text: str) -> list[float]:
        """Compute semantic embedding via Google GenAI (caching the working model to avoid 404 roundtrips)."""
        cleaned = (text or "").strip()[:6000]
        if not cleaned:
            return local_semantic_vector("")
        candidates = (
            (self._preferred_embed_model,)
            if self._preferred_embed_model
            else ("gemini-embedding-001", "text-embedding-004")
        )
        for emb_model in candidates:
            try:
                res = self._client.models.embed_content(model=emb_model, contents=cleaned)
                embeddings = getattr(res, "embeddings", None) or []
                if embeddings and getattr(embeddings[0], "values", None):
                    self._preferred_embed_model = emb_model
                    return [float(x) for x in embeddings[0].values]
            except Exception as exc:
                logger.debug("Embedding model %s falló (%s), probando alternativa...", emb_model, exc)
        return local_semantic_vector(cleaned)
