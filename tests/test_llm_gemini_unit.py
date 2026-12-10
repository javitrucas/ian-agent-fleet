"""Unit tests for GoogleGenAIClient schema conversion and tool-call parsing."""

from __future__ import annotations

from types import SimpleNamespace

from google.genai import types

from src.core.interfaces import ToolSpec
from src.core.llm_gemini import GoogleGenAIClient, _json_schema_to_genai, _to_genai_tools


def test_json_schema_conversion_handles_nested_arrays_and_enums() -> None:
    schema = _json_schema_to_genai(
        {
            "type": "object",
            "properties": {
                "folder": {"type": "string", "enum": ["00_Inbox", "01_Proyectos"]},
                "tags": {"type": "array", "items": {"type": "string"}},
                "force": {"type": "boolean"},
            },
            "required": ["folder"],
        }
    )
    assert schema.type == types.Type.OBJECT
    assert schema.properties["folder"].enum == ["00_Inbox", "01_Proyectos"]
    assert schema.properties["tags"].type == types.Type.ARRAY
    assert schema.properties["tags"].items.type == types.Type.STRING
    assert schema.required == ["folder"]


def test_google_genai_client_parses_function_calls_and_usage(monkeypatch) -> None:
    captured = {}

    class _FakeModels:
        def generate_content(self, *, model, contents, config):
            captured["model"] = model
            captured["config"] = config
            fc = SimpleNamespace(id="call_1", name="list_notes", args={"folder": "01_Proyectos"})
            part = SimpleNamespace(function_call=fc, text=None)
            raw_content = SimpleNamespace(parts=[part])
            return SimpleNamespace(
                candidates=[SimpleNamespace(content=raw_content)],
                usage_metadata=SimpleNamespace(prompt_token_count=42, candidates_token_count=11),
            )

    monkeypatch.setattr("src.core.llm_gemini.genai.Client", lambda api_key: SimpleNamespace(models=_FakeModels()))

    client = GoogleGenAIClient(api_key="fake-key")
    tools = _to_genai_tools(
        [
            ToolSpec(
                name="list_notes",
                description="List notes",
                parameters={"type": "object", "properties": {"folder": {"type": "string"}}},
                func=lambda folder="": {},
            )
        ]
    )
    assert tools is not None

    res = client.generate(
        model="gemini-2.5-flash-lite",
        system_instruction="test",
        messages=[client.make_user_message("lista mis notas")],
        tools=[
            ToolSpec(
                name="list_notes",
                description="List notes",
                parameters={"type": "object", "properties": {"folder": {"type": "string"}}},
                func=lambda folder="": {},
            )
        ],
        max_output_tokens=512,
        thinking_budget=0,
    )

    assert captured["model"] == "gemini-2.5-flash-lite"
    assert res.input_tokens == 42
    assert res.output_tokens == 11
    assert len(res.function_calls) == 1
    assert res.function_calls[0].name == "list_notes"
    assert res.function_calls[0].args == {"folder": "01_Proyectos"}


def test_google_genai_client_retries_and_falls_back_on_503(monkeypatch) -> None:
    calls = []

    class _FakeModels:
        def generate_content(self, *, model, contents, config):
            calls.append(model)
            if model == "gemini-3.1-flash-lite":
                raise RuntimeError("503 UNAVAILABLE")
            part = SimpleNamespace(function_call=None, text="OK fallback")
            return SimpleNamespace(
                candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))],
                usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=2),
            )

    monkeypatch.setattr("src.core.llm_gemini.time.sleep", lambda _s: None)
    monkeypatch.setattr("src.core.llm_gemini.genai.Client", lambda api_key: SimpleNamespace(models=_FakeModels()))

    client = GoogleGenAIClient(api_key="fake-key")
    res = client.generate(
        model="gemini-3.1-flash-lite",
        system_instruction="test",
        messages=[client.make_user_message("hola")],
    )
    assert res.text == "OK fallback"
    assert calls == ["gemini-3.1-flash-lite", "gemini-flash-lite-latest"]


def test_google_genai_client_transcribes_audio(monkeypatch) -> None:
    captured = {}

    class _FakeModels:
        def generate_content(self, *, model, contents, config):
            captured["model"] = model
            captured["contents"] = contents
            return SimpleNamespace(text="Resume mis gastos de diciembre")

    monkeypatch.setattr("src.core.llm_gemini.genai.Client", lambda api_key: SimpleNamespace(models=_FakeModels()))
    client = GoogleGenAIClient(api_key="fake-key")
    transcript = client.transcribe_audio(audio_bytes=b"OggS\x00\x02", mime_type="audio/ogg")
    assert transcript == "Resume mis gastos de diciembre"
    assert captured["model"] == "gemini-3.1-flash-lite"


def test_json_schema_strips_empty_enum_values() -> None:
    from src.core.llm_gemini import _json_schema_to_genai

    schema = _json_schema_to_genai(
        {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["", "global", "calendar"]},
            },
        }
    )
    assert schema.properties["scope"].enum == ["global", "calendar"]


def test_google_genai_client_sets_35s_http_timeout(monkeypatch) -> None:
    captured = {}

    def _fake_client(*, api_key, http_options=None):
        captured["api_key"] = api_key
        captured["http_options"] = http_options
        return SimpleNamespace(models=SimpleNamespace())

    monkeypatch.setattr("src.core.llm_gemini.genai.Client", _fake_client)
    GoogleGenAIClient(api_key="fake-key")
    assert captured["http_options"] is not None
    assert captured["http_options"].timeout == 35000
    assert captured["http_options"].retry_options.attempts == 1
