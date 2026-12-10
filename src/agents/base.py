"""Base runner for specialist agents with bounded tool execution and SQLite logging."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.config import Settings
from src.core.agent_catalog import (
    resolve_agent_thinking_level,
    thinking_level_to_effort,
    thinking_level_to_gemini_budget,
)
from src.core.agy_bridge_client import check_agy_bridge_health, is_agy_cli_model, run_agent_via_agy_bridge
from src.core.antigravity_adapter import is_antigravity_model, run_agent_via_antigravity_sdk
from src.core.database import Database
from src.core.interfaces import (
    AgentExecutionResult,
    LLMClient,
    PendingConfirmationInfo,
    ToolExecutionRecord,
    ToolSpec,
)

logger = logging.getLogger(__name__)

_MUTATING_OR_USEFUL_TOOLS = {
    "create_note",
    "append_or_edit_note",
    "upsert_note",
    "organize_or_move_note",
    "link_notes",
    "append_daily_note",
    "create_reminder",
    "complete_reminder",
    "create_event",
    "update_event",
    "delete_event",
    "create_visual_artifact",
    "create_activity",
    "create_playlist",
    "add_tracks_to_playlist",
}


def format_graceful_tool_recovery(tools: list[ToolExecutionRecord], exc: Exception) -> str:
    """Summarize already-executed tools when a post-tool LLM synthesis step hits 429/503."""
    lines: list[str] = []
    for rec in tools:
        if rec.tool_name.startswith("delegate_to_"):
            continue
        marker = "✅" if rec.status in {"ok", "created", "updated", "moved", "linked"} else "⚠️"
        detail = ""
        try:
            parsed = json.loads(rec.result_preview)
            if isinstance(parsed, dict):
                path = parsed.get("path") or parsed.get("new_path") or parsed.get("obsidian_path")
                st = parsed.get("status")
                msg = parsed.get("message")
                pieces = [str(p) for p in (st, path, msg) if p]
                detail = " — ".join(pieces)
        except Exception:
            detail = rec.result_preview[:120]
        if not detail:
            detail = rec.status
        lines.append(f"- {marker} `{rec.tool_name}`: {detail}")

    summary_block = "\n".join(lines[:6])
    err_short = str(exc).splitlines()[0][:180]
    return (
        "Las acciones principales **sí llegaron a ejecutarse**, aunque el modelo se quedó sin cuota "
        f"al redactar el cierre (`{err_short}`):\n\n{summary_block}"
    )


def resolve_max_tool_iterations(db: Database, settings: Settings) -> int:
    """Resolve effective per-turn tool-step budget from runtime settings or env."""
    try:
        saved = db.get_runtime_settings()
        raw = saved.get("max_tool_iterations")
        if raw is not None:
            return max(4, min(60, int(raw)))
    except Exception:
        pass
    return max(4, min(60, int(getattr(settings, "max_tool_iterations", 24) or 24)))


def synthesize_after_max_steps(
    *,
    llm_client: LLMClient,
    model: str,
    system_instruction: str,
    messages: list[Any],
    max_output_tokens: int,
    thinking_budget: int | None,
    tools_executed: list[ToolExecutionRecord],
    is_orchestrator: bool = False,
) -> tuple[str, int, int]:
    """Run one final tool-free LLM turn to synthesize all gathered data instead of truncating."""
    role_desc = "coordinación" if is_orchestrator else "investigación y ejecución"
    synth_messages = [
        *messages,
        llm_client.make_user_message(
            f"[SISTEMA] Has alcanzado el presupuesto máximo de pasos de herramientas ({role_desc}) para este turno. "
            "NO llames a ninguna herramienta más. Sintetiza ahora en una respuesta clara, útil y en español "
            "todo lo que ya hayas recopilado o ejecutado. Si alguna sub-parte quedó pendiente por falta de pasos, "
            "indícalo brevemente al final para que el usuario decida si continuar."
        ),
    ]
    try:
        final_turn = llm_client.generate(
            model=model,
            system_instruction=system_instruction,
            messages=synth_messages,
            tools=None,
            max_output_tokens=max_output_tokens,
            thinking_budget=thinking_budget,
        )
        reply = (final_turn.text or "").strip()
        if reply:
            return reply, final_turn.input_tokens, final_turn.output_tokens
    except Exception as exc:
        logger.warning("Fallo en síntesis final tras límite de pasos (%s): %s", model, exc)
        if tools_executed:
            return format_graceful_tool_recovery(tools_executed, exc), 0, 0

    if tools_executed:
        return (
            format_graceful_tool_recovery(
                tools_executed,
                RuntimeError("Límite de pasos alcanzado; aquí está el resumen de herramientas ejecutadas."),
            ),
            0,
            0,
        )
    return (
        "Alcancé el máximo de pasos permitidos para esta consulta sin obtener una respuesta final del modelo.",
        0,
        0,
    )


class SpecialistAgent:
    """Executes a bounded tool-calling loop for a single specialized agent."""

    def __init__(
        self,
        *,
        name: str,
        description: str,
        system_prompt_builder: Callable[[], str],
        model_name: str,
        tools: list[ToolSpec],
        llm_client: LLMClient,
        db: Database,
        settings: Settings,
    ) -> None:
        self.name = name
        self.description = description
        self.system_prompt_builder = system_prompt_builder
        self.model_name = model_name
        self.tools = tools
        self._tool_map = {t.name: t for t in tools}
        self.llm_client = llm_client
        self.db = db
        self.settings = settings

    def run(
        self,
        *,
        session_id: str,
        turn_id: str,
        task: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> AgentExecutionResult:
        """Execute the specialist task with tool calls logged to SQLite."""
        messages: list[Any] = [self.llm_client.make_user_message(task)]
        tools_executed: list[ToolExecutionRecord] = []
        pending_confirmations: list[PendingConfirmationInfo] = []
        total_in = 0
        total_out = 0
        final_text = ""

        system_prompt = apply_runtime_personality(self.db, self.name, self.system_prompt_builder())

        active_model = self.model_name
        chooser = getattr(self.llm_client, "choose_best_model", None)
        if active_model.strip().lower() in {
            "auto",
            "auto-free",
            "auto-cheap",
            "auto-smart",
            "smart",
            "inteligente",
            "best-free",
            "gratis",
            "barato",
            "free",
        } and callable(chooser):
            active_model = chooser(active_model)
        configured_thinking = resolve_agent_thinking_level(self.db, self.name)
        max_steps = resolve_max_tool_iterations(self.db, self.settings)
        if not self.settings.use_mock_llm and (is_agy_cli_model(active_model) or is_antigravity_model(active_model)):
            effective_key = (
                (self.settings.engineer_api_key or self.settings.gemini_api_key)
                if self.name == "engineer"
                else self.settings.gemini_api_key
            )
            saved_rt = self.db.get_runtime_settings()
            use_vertex = (
                bool(saved_rt["engineer_use_vertex"])
                if self.name == "engineer" and isinstance(saved_rt.get("engineer_use_vertex"), bool)
                else (self.settings.engineer_use_vertex if self.name == "engineer" else False)
            )
            ws_path = self.settings.repo_path if self.name == "engineer" else self.settings.vault_path
            try:
                if is_agy_cli_model(active_model):
                    sdk_res = run_agent_via_agy_bridge(
                        bridge_url=self.settings.agy_bridge_url,
                        bridge_token=self.settings.agy_bridge_token,
                        agent_name=self.name,
                        model_name=active_model,
                        system_instruction=system_prompt,
                        prompt_text=task,
                        tools=self.tools,
                        session_id=session_id,
                        turn_id=turn_id,
                        db=self.db,
                        max_iterations=max_steps,
                        effort=thinking_level_to_effort(
                            configured_thinking,
                            active_model,
                            default="medium" if self.name == "engineer" else "low",
                        ),
                        on_event=on_event,
                    )
                else:
                    sdk_res = run_agent_via_antigravity_sdk(
                        agent_name=self.name,
                        model_name=active_model,
                        api_key=effective_key,
                        use_vertex=use_vertex,
                        workspace_path=ws_path,
                        system_instruction=system_prompt,
                        prompt_text=task,
                        tools=self.tools,
                        session_id=session_id,
                        turn_id=turn_id,
                        db=self.db,
                        on_event=on_event,
                    )
                self.db.log_agent_run(
                    session_id=session_id,
                    turn_id=turn_id,
                    agent_name=self.name,
                    model_name=active_model,
                    input_tokens=sdk_res["input_tokens"],
                    output_tokens=sdk_res["output_tokens"],
                    summary=sdk_res["reply"],
                )
                return AgentExecutionResult(
                    reply=sdk_res["reply"],
                    agents_used=[self.name],
                    tools_executed=sdk_res["tools_executed"],
                    pending_confirmations=sdk_res["pending_confirmations"],
                    input_tokens=sdk_res["input_tokens"],
                    output_tokens=sdk_res["output_tokens"],
                )
            except Exception as exc:
                err_low = str(exc).lower()
                if (
                    is_agy_cli_model(active_model)
                    or "429" in err_low
                    or "resource_exhausted" in err_low
                    or "quota" in err_low
                ):
                    active_model = (
                        self.settings.gemini_model
                        if not is_antigravity_model(self.settings.gemini_model)
                        and not is_agy_cli_model(self.settings.gemini_model)
                        else "gemini-3.1-flash-lite"
                    ) or "gemini-3.1-flash-lite"
                    logger.warning(
                        "Especialista %s (%s) no disponible (%s); fallback automático a %s.",
                        self.name,
                        self.model_name,
                        exc,
                        active_model,
                    )
                else:
                    raise

        token_limit = getattr(self, "max_output_tokens_override", None) or self.settings.max_output_tokens
        effective_budget = thinking_level_to_gemini_budget(
            configured_thinking,
            active_model,
            default_budget=self.settings.thinking_budget,
        )
        call_counts: dict[str, int] = {}
        for step in range(max_steps):
            try:
                turn_res = self.llm_client.generate(
                    model=active_model,
                    system_instruction=system_prompt,
                    messages=messages,
                    tools=self.tools,
                    max_output_tokens=token_limit,
                    thinking_budget=effective_budget,
                )
            except Exception as exc:
                err_low = str(exc).lower()
                if not self.settings.use_mock_llm and any(
                    k in err_low for k in ("503", "unavailable", "429", "resource_exhausted", "quota")
                ):
                    bridge = check_agy_bridge_health(
                        self.settings.agy_bridge_url,
                        token=self.settings.agy_bridge_token,
                        timeout_sec=0.4,
                    )
                    if bridge.get("reachable") and bridge.get("agy_installed"):
                        logger.warning(
                            "Especialista %s (%s) en saturación API (%s); failover a agy-cli/gemini-4-hydrogen-low.",
                            self.name,
                            active_model,
                            exc,
                        )
                        active_model = "agy-cli/gemini-4-hydrogen-low"
                        sdk_res = run_agent_via_agy_bridge(
                            bridge_url=self.settings.agy_bridge_url,
                            bridge_token=self.settings.agy_bridge_token,
                            agent_name=self.name,
                            model_name=active_model,
                            system_instruction=system_prompt,
                            prompt_text=task,
                            tools=self.tools,
                            session_id=session_id,
                            turn_id=turn_id,
                            db=self.db,
                            max_iterations=max_steps,
                            effort="low",
                            on_event=on_event,
                        )
                        total_in += sdk_res["input_tokens"]
                        total_out += sdk_res["output_tokens"]
                        tools_executed.extend(sdk_res["tools_executed"])
                        pending_confirmations.extend(sdk_res["pending_confirmations"])
                        final_text = sdk_res["reply"]
                        break
                if tools_executed and any(
                    t.tool_name in _MUTATING_OR_USEFUL_TOOLS or t.status in {"ok", "created", "updated", "moved", "linked"}
                    for t in tools_executed
                ):
                    logger.warning(
                        "Especialista %s falló tras ejecutar %d tools (%s); devolviendo confirmación parcial.",
                        self.name,
                        len(tools_executed),
                        exc,
                    )
                    final_text = format_graceful_tool_recovery(tools_executed, exc)
                    break
                raise
            total_in += turn_res.input_tokens
            total_out += turn_res.output_tokens

            if not turn_res.function_calls:
                final_text = turn_res.text or "Tarea completada."
                break

            messages.append(self.llm_client.make_model_message(turn_res.text, turn_res.raw_content))

            tool_results: list[dict[str, Any]] = []
            for call in turn_res.function_calls:
                if on_event is not None:
                    on_event({"type": "tool_call", "agent": self.name, "tool": call.name})
                tool = self._tool_map.get(call.name)
                if not tool:
                    payload = {"status": "error", "message": f"Herramienta desconocida: {call.name}"}
                    status = "error"
                else:
                    call_sig = f"{call.name}:{json.dumps(call.args, sort_keys=True, ensure_ascii=False, default=str)}"
                    call_counts[call_sig] = call_counts.get(call_sig, 0) + 1
                    if call_counts[call_sig] >= 3:
                        logger.warning("Bucle repetitivo detectado en %s: %s", self.name, call.name)
                        payload = {
                            "status": "loop_prevented",
                            "message": (
                                f"Ya llamaste a `{call.name}` con exactamente los mismos parámetros {call_counts[call_sig] - 1} veces. "
                                "Usa la información que ya obtuviste en turnos anteriores y responde directamente."
                            ),
                        }
                        status = "loop_prevented"
                    else:
                        try:
                            raw_result = tool.func(**call.args)
                            payload = raw_result if isinstance(raw_result, dict) else {"result": raw_result}
                            status = str(payload.get("status", "ok"))
                        except Exception as exc:
                            logger.exception("Error ejecutando herramienta %s en %s", call.name, self.name)
                            payload = {"status": "error", "message": str(exc)}
                            status = "error"

                if on_event is not None:
                    on_event({"type": "tool_result", "agent": self.name, "tool": call.name, "status": status})

                if payload.get("status") == "confirmation_required" and "confirmation_id" in payload:
                    conf_id = int(payload["confirmation_id"])
                    row = self.db.get_pending_confirmation(conf_id, session_id=session_id)
                    pending_confirmations.append(
                        PendingConfirmationInfo(
                            confirmation_id=conf_id,
                            action_type=row["action_type"] if row else call.name,
                            summary_text=row["summary_text"] if row else payload.get("message", ""),
                        )
                    )

                preview = json.dumps(payload, ensure_ascii=False, default=str)[:800]
                self.db.log_tool_call(
                    session_id=session_id,
                    turn_id=turn_id,
                    agent_name=self.name,
                    tool_name=call.name,
                    arguments=call.args,
                    result_preview=preview,
                    status=status,
                )
                tools_executed.append(
                    ToolExecutionRecord(
                        agent_name=self.name,
                        tool_name=call.name,
                        arguments=call.args,
                        result_preview=preview,
                        status=status,
                    )
                )
                tool_results.append(payload)

            messages.append(self.llm_client.make_tool_results_message(turn_res.function_calls, tool_results))
        else:
            final_text, syn_in, syn_out = synthesize_after_max_steps(
                llm_client=self.llm_client,
                model=active_model,
                system_instruction=system_prompt,
                messages=messages,
                max_output_tokens=token_limit,
                thinking_budget=effective_budget,
                tools_executed=tools_executed,
                is_orchestrator=False,
            )
            total_in += syn_in
            total_out += syn_out

        self.db.log_agent_run(
            session_id=session_id,
            turn_id=turn_id,
            agent_name=self.name,
            model_name=active_model,
            input_tokens=total_in,
            output_tokens=total_out,
            summary=final_text,
        )

        return AgentExecutionResult(
            reply=final_text,
            agents_used=[self.name],
            tools_executed=tools_executed,
            pending_confirmations=pending_confirmations,
            input_tokens=total_in,
            output_tokens=total_out,
        )


def current_datetime_context(timezone_name: str) -> str:
    """Return formatted local date/time string for agent prompts."""
    try:
        tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        tz = timezone.utc
    now = datetime.now(tz)
    return f"Fecha y hora actual ({timezone_name}): {now.strftime('%Y-%m-%d %H:%M')} (ISO: {now.isoformat()})"


_WRITING_TONE_INSTRUCTIONS: dict[str, str] = {
    "cercano": (
        "ESTILO DE COMUNICACIÓN (CERCANO Y HUMANO):\n"
        "- Habla como una persona de confianza en español de España: natural, cálida, clara y directa.\n"
        "- Evita por completo muletillas robóticas ('Entendido, procedo a...', 'He realizado la gestión...', 'Como IA...'), "
        "repetir mecánicamente la pregunta del usuario o volcar JSON crudo.\n"
        "- Ve al grano con naturalidad, usa negritas o listas ligeras cuando aporten claridad, y confirma los pasos críticos sin sonar burocrático."
    ),
    "equilibrado": (
        "ESTILO DE COMUNICACIÓN (EQUILIBRADO):\n"
        "- Mantén un tono amable, claro, ordenado y natural en español, evitando frases robóticas o burocráticas.\n"
        "- Prioriza respuestas bien estructuradas con los datos exactos y un cierre útil."
    ),
    "directo": (
        "ESTILO DE COMUNICACIÓN (DIRECTO AL GRANO):\n"
        "- Sé breve, preciso y natural en español: prioriza el dato, la acción ejecutada o el resumen en pocas líneas, "
        "sin rodeos ni fórmulas de cortesía innecesarias."
    ),
}


def apply_runtime_personality(db: Database, agent_name: str, base_prompt: str) -> str:
    """Append active writing tone guidance and user-customized instructions stored in SQLite."""
    try:
        saved = db.get_runtime_settings()
    except Exception:
        return base_prompt

    result = base_prompt
    tone = str(saved.get("writing_tone") or "cercano").strip().lower()
    tone_block = _WRITING_TONE_INSTRUCTIONS.get(tone) or _WRITING_TONE_INSTRUCTIONS["cercano"]
    result = f"{result}\n\n{tone_block}"

    custom_map = saved.get("agent_custom_prompts")
    if isinstance(custom_map, dict):
        custom_text = str(custom_map.get(agent_name, "") or "").strip()
        if custom_text:
            result = f"{result}\n\nPERSONALIDAD E INSTRUCCIONES PERSONALIZADAS DEL USUARIO:\n{custom_text}"
    return result
