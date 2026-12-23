"""Zero-cost deterministic mock LLM client for offline end-to-end testing."""

from __future__ import annotations

import json
import uuid
from typing import Any, Callable

from src.core.embeddings import local_semantic_vector
from src.core.interfaces import LLMTurnResult, ToolCallRequest, ToolSpec


class MockLLMClient:
    """Simulates orchestrator and specialist tool routing without calling any external API."""

    def embed_text(self, text: str) -> list[float]:
        return local_semantic_vector(text)

    def make_user_message(self, text: str) -> dict[str, Any]:
        return {"role": "user", "text": text}

    def make_model_message(self, text: str, raw_content: Any = None) -> dict[str, Any]:
        if isinstance(raw_content, dict):
            return raw_content
        return {"role": "model", "text": text}

    def make_tool_results_message(
        self,
        calls: list[ToolCallRequest],
        results: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "role": "tool",
            "results": [{"name": c.name, "response": r} for c, r in zip(calls, results, strict=True)],
        }

    def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        mime_type: str = "audio/ogg",
        model: str = "gemini-3.1-flash-lite",
    ) -> str:
        if not audio_bytes:
            return "[SIN_VOZ]"
        return "¿Qué tengo en mi calendario esta semana?"

    def analyze_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        prompt: str = "",
        model: str = "gemini-3.1-flash-lite",
        instruction: str = "",
    ) -> str:
        if not image_bytes:
            return "Imagen vacía."
        return (
            "Análisis visual de la imagen adjunta (pizarra/ticket/captura): "
            "elementos clave detectados y listos para incorporar a Obsidian."
        )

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
        res = self._generate_inner(
            model=model,
            system_instruction=system_instruction,
            messages=messages,
            tools=tools,
            max_output_tokens=max_output_tokens,
            thinking_budget=thinking_budget,
        )
        if on_token is not None and not res.function_calls and res.text:
            words = res.text.split(" ")
            step = 4
            for i in range(0, len(words), step):
                chunk = " ".join(words[i : i + step])
                if i + step < len(words):
                    chunk += " "
                on_token(chunk)
        return res

    def _generate_inner(
        self,
        *,
        model: str,
        system_instruction: str,
        messages: list[Any],
        tools: list[ToolSpec] | None = None,
        max_output_tokens: int = 1024,
        thinking_budget: int | None = 0,
    ) -> LLMTurnResult:
        tool_names = {t.name for t in (tools or [])}
        last_msg = messages[-1] if messages else {}

        is_ian = "cargar_herramientas" in tool_names

        user_text = ""
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "user":
                user_text = msg.get("text", "")
                break
        lower = user_text.lower()

        # If we just received tool output, format a clean final answer
        if isinstance(last_msg, dict) and last_msg.get("role") == "tool":
            results = last_msg.get("results", [])
            names = [str(r.get("name", "")) for r in results]
            if not is_ian:
                # Specialist agents: chain search -> create/update if needed
                return self._handle_specialist_after_tool(messages, results, tool_names)
            if any(n.startswith("delegate_to_") for n in names):
                # Ian summarizing a specialist's output
                parts = []
                for item in results:
                    resp = item.get("response", {})
                    if isinstance(resp, dict) and "reply" in resp:
                        parts.append(str(resp["reply"]))
                    else:
                        parts.append(json.dumps(resp, ensure_ascii=False))
                return LLMTurnResult(text="\n\n".join(parts))
            if "cargar_herramientas" not in names:
                # Ian used a package tool directly: same chaining as the old specialists
                return self._handle_specialist_after_tool(messages, results, tool_names)
            # Package just loaded: fall through to the first call of that domain.

        # Ian (orchestrator) routing: package domains are handled by Ian itself.
        if is_ian:
            domains = (
                ("notas", "search_notes", ["nota", "obsidian", "proyecto", "apunte", "diario", "busca en mis notas", "vault"]),
                ("agenda", "list_events", ["calendario", "evento", "reunión", "reunion", "agenda", "cita", "disponibilidad", "hueco"]),
            )
            for tk_id, marker, words in domains:
                if any(k in lower for k in words):
                    if marker not in tool_names:
                        return LLMTurnResult(
                            text="",
                            function_calls=[
                                ToolCallRequest(id=str(uuid.uuid4()), name="cargar_herramientas", args={"paquetes": [tk_id]})
                            ],
                        )
                    tool_names = {marker} | {n for n in tool_names if n not in {"search_notes", "list_events", "summarize_expenses"}}
                    break
            else:
                if any(k in lower for k in ["gráfica", "grafica", "gráfico", "grafico", "diagrama", "natalia", "visual"]) and "delegate_to_graphics" in tool_names:
                    return LLMTurnResult(
                        text="",
                        function_calls=[
                            ToolCallRequest(id=str(uuid.uuid4()), name="delegate_to_graphics", args={"task": user_text})
                        ],
                    )
                if any(k in lower for k in ["gasto", "finanza", "dinero", "presupuesto", "sheet", "hoja", "mes", "euro"]):
                    if "summarize_expenses" not in tool_names:
                        return LLMTurnResult(
                            text="",
                            function_calls=[
                                ToolCallRequest(id=str(uuid.uuid4()), name="cargar_herramientas", args={"paquetes": ["finanzas"]})
                            ],
                        )
                    tool_names = {"summarize_expenses"}
                elif any(k in lower for k in ["código", "codigo", "repo", "repositorio", "arquitectura", "actualizacion", "actualización", "dockerfile", "fichero", "archivo"]) and "delegate_to_engineer" in tool_names:
                    return LLMTurnResult(
                        text="",
                        function_calls=[
                            ToolCallRequest(id=str(uuid.uuid4()), name="delegate_to_engineer", args={"task": user_text})
                        ],
                    )
                else:
                    return LLMTurnResult(
                        text=(
                            "Soy Ian en modo simulador (`USE_MOCK_LLM=true`). "
                            "Puedo ayudarte con:\n"
                            "• **Notas de Obsidian:** busca o crea notas en tu vault.\n"
                            "• **Agenda:** consulta eventos, disponibilidad o agenda citas.\n"
                            "• **Finanzas:** resume tus gastos."
                        )
                    )

        # Specialist initial calls
        if "search_notes" in tool_names:
            if any(k in lower for k in ["crea", "nueva", "apunta", "añade", "guarda"]):
                return LLMTurnResult(
                    text="",
                    function_calls=[
                        ToolCallRequest(
                            id=str(uuid.uuid4()),
                            name="search_notes",
                            args={"query": user_text, "folders": ["01_Proyectos", "02_Areas"]},
                        )
                    ],
                )
            if "lista" in lower or "listar" in lower:
                return LLMTurnResult(
                    text="",
                    function_calls=[ToolCallRequest(id=str(uuid.uuid4()), name="list_notes", args={})],
                )
            return LLMTurnResult(
                text="",
                function_calls=[
                    ToolCallRequest(id=str(uuid.uuid4()), name="search_notes", args={"query": user_text})
                ],
            )

        if "list_events" in tool_names:
            if any(k in lower for k in ["elimina", "borra", "cancela"]):
                return LLMTurnResult(
                    text="",
                    function_calls=[ToolCallRequest(id=str(uuid.uuid4()), name="list_events", args={})],
                )
            if any(k in lower for k in ["agenda", "crea", "programa", "reserva"]):
                return LLMTurnResult(
                    text="",
                    function_calls=[ToolCallRequest(id=str(uuid.uuid4()), name="list_events", args={})],
                )
            return LLMTurnResult(
                text="",
                function_calls=[ToolCallRequest(id=str(uuid.uuid4()), name="list_events", args={})],
            )

        if "summarize_expenses" in tool_names:
            return LLMTurnResult(
                text="",
                function_calls=[ToolCallRequest(id=str(uuid.uuid4()), name="summarize_expenses", args={})],
            )

        if "get_repo_overview" in tool_names:
            return LLMTurnResult(
                text="",
                function_calls=[ToolCallRequest(id=str(uuid.uuid4()), name="get_repo_overview", args={})],
            )

        if "create_visual_artifact" in tool_names:
            mock_svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="560" height="260" viewBox="0 0 560 260">'
                '<rect width="560" height="260" rx="14" fill="#0B101B" />'
                '<rect x="60" y="120" width="80" height="100" rx="8" fill="#38BDF8" />'
                '<rect x="180" y="70" width="80" height="150" rx="8" fill="#34D399" />'
                '<rect x="300" y="95" width="80" height="125" rx="8" fill="#FB7185" />'
                '<rect x="420" y="55" width="80" height="165" rx="8" fill="#A78BFA" />'
                "</svg>"
            )
            return LLMTurnResult(
                text="",
                function_calls=[
                    ToolCallRequest(
                        id=str(uuid.uuid4()),
                        name="create_visual_artifact",
                        args={
                            "title": "Comparativa de prueba (Natalia)",
                            "kind": "chart",
                            "summary": "Gráfica interactiva simulada generada por Natalia.",
                            "interactive_html": "",
                            "static_svg": mock_svg,
                        },
                    )
                ],
            )

        return LLMTurnResult(text=f"[MockLLM:{model}] Solicitud procesada: {user_text}")

    def _handle_specialist_after_tool(
        self,
        messages: list[Any],
        results: list[dict[str, Any]],
        tool_names: set[str],
    ) -> LLMTurnResult:
        user_text = ""
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "user":
                user_text = msg.get("text", "")
                break
        lower = user_text.lower()

        first = results[0] if results else {}
        tool_name = first.get("name", "")
        resp = first.get("response", {})

        if tool_name == "search_notes" and "create_note" in tool_names and any(
            k in lower for k in ["crea", "nueva", "apunta", "añade", "guarda"]
        ):
            matches = resp.get("matches", []) if isinstance(resp, dict) else []
            if matches:
                target = matches[0]["path"]
                return LLMTurnResult(
                    text="",
                    function_calls=[
                        ToolCallRequest(
                            id=str(uuid.uuid4()),
                            name="append_or_edit_note",
                            args={
                                "relative_path": target,
                                "section_content": user_text,
                                "section_title": "Actualización",
                            },
                        )
                    ],
                )
            return LLMTurnResult(
                text="",
                function_calls=[
                    ToolCallRequest(
                        id=str(uuid.uuid4()),
                        name="create_note",
                        args={
                            "folder": "00_Inbox",
                            "title": user_text[:40].strip() or "Nota rápida",
                            "content": user_text,
                            "tags": ["demo", "inbox"],
                            "summary": f"Nota generada desde: {user_text[:80]}",
                        },
                    )
                ],
            )

        if tool_name == "list_events" and "delete_event" in tool_names and any(
            k in lower for k in ["elimina", "borra", "cancela"]
        ):
            events = resp.get("events", []) if isinstance(resp, dict) else []
            if events:
                return LLMTurnResult(
                    text="",
                    function_calls=[
                        ToolCallRequest(
                            id=str(uuid.uuid4()),
                            name="delete_event",
                            args={"event_id": events[0]["id"], "confirmed": False},
                        )
                    ],
                )

        return LLMTurnResult(
            text=f"Resultado ({tool_name}):\n```json\n{json.dumps(resp, ensure_ascii=False, indent=2)[:1500]}\n```"
        )
