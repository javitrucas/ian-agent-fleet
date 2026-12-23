"""Authenticated voice transport for the web app. The fleet still owns tool execution."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from uuid import uuid4
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from src.core.tracing import TurnTracer
from src.interfaces.live_stage import STAGE_INSTRUCTION, STAGE_TOOL_NAMES, LiveStage, StageHub, install_live_stage, stage_tools
from src.interfaces.web_security import websocket_authorized

if TYPE_CHECKING:
    from src.factory import AppContainer

log = logging.getLogger(__name__)
_SESSION_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_MODEL = "gemini-4-live"
_INSTRUCTION = (
    "Eres Ian, el asistente de la flota. Habla en español y en frases breves. "
    "Responde directamente a los saludos, a las preguntas generales y a las aclaraciones sobre lo que acabas de decir. "
    "Usa pedir_a_ian si el usuario pide acceder a sus datos, consultar datos actuales o la cuota, "
    "ejecutar una acción o encargar trabajo a un especialista. Solo la flota tiene acceso a esos servicios. "
    "Mientras trabaja, di en una frase que estás consultando y sigue escuchando. "
    "Si el usuario te vuelve a hablar, contéstale si puedes y no repitas una consulta ya iniciada. "
    "Al recibir el resultado, explica qué ocurrió sin inventar datos ni acciones. "
    "Las confirmaciones se revisan en el chat."
    + STAGE_INSTRUCTION
)



def _new_trace(session_id: str) -> TurnTracer:
    trace = TurnTracer(turn_id=uuid4().hex[:12], session_id=session_id, user_message="")
    trace.route_kind = "live_voice"
    return trace


def _export_voice_trace(
    container: AppContainer, trace: TurnTracer, *, call_id: str, name: str, user: str = "", reply: str = "",
    screen: Any = None,
) -> None:
    exporter = getattr(container.orchestrator, "trace_exporter", None)
    if exporter is None:
        return
    try:
        payload = trace.finalize()
        payload.update(trace_name=name, call_id=call_id, user_message=user.strip(), screen=screen)
        exporter.export(payload, reply=reply.strip())
    except Exception:
        log.warning("No se pudo preparar la traza de la llamada", exc_info=True)


def install_live_voice(app: FastAPI, container: AppContainer) -> None:
    active_sessions: set[str] = set()
    fleet_jobs: set[asyncio.Task] = set()
    hub = install_live_stage(app)

    @app.websocket("/api/voice/live")
    async def live_voice(socket: WebSocket) -> None:
        settings = container.settings
        session_id = socket.query_params.get("session_id", "")
        if not _SESSION_ID.fullmatch(session_id) or not websocket_authorized(
            socket, token=settings.web_auth_token, allowed_hosts_raw=settings.web_allowed_hosts,
        ):
            await socket.close(code=1008)
            return
        await socket.accept()
        if active_sessions or len(fleet_jobs) >= 1:
            await socket.send_json({"event": "unavailable", "message": "Ya hay una llamada o consulta en curso."})
            await socket.close()
            return
        if not settings.gemini_api_key or settings.use_mock_llm:
            await socket.send_json({"event": "unavailable", "message": "El servicio de llamada no está configurado."})
            await socket.close()
            return
        active_sessions.add(session_id)
        call_id = uuid4().hex[:12]
        connection_trace = _new_trace(session_id)
        summary: dict[str, Any] = {"final": "el usuario ha colgado"}
        try:
            async with asyncio.timeout(600):
                await run_live_voice(socket, container, session_id, fleet_jobs, call_id, hub, summary)
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            connection_trace.status = "error"
            summary["final"] = f"corte: {type(exc).__name__}"
            connection_trace.record_span(name="live:connection_error", kind="transport", agent="orchestrator",
                                         start_ms=connection_trace.elapsed_ms(), status="error", detail=f"{type(exc).__name__}: {exc}")
            log.warning("Live voice ended: %s (%s)", type(exc).__name__, getattr(exc, "code", ""))
            try:
                await socket.send_json({
                    "event": "unavailable",
                    "message": "La llamada se ha desconectado. Puedes enviar el audio reciente como nota.",
                })
            except (RuntimeError, OSError, WebSocketDisconnect):
                pass
        finally:
            active_sessions.discard(session_id)
            _export_voice_trace(container, connection_trace, call_id=call_id, name="voice:llamada",
                                reply=json.dumps(summary, ensure_ascii=False, default=str))
            try:
                await socket.close()
            except (RuntimeError, OSError, WebSocketDisconnect):
                pass


async def run_live_voice(
    socket: WebSocket, container: AppContainer, session_id: str, fleet_jobs: set[asyncio.Task], call_id: str,
    hub: StageHub, summary: dict[str, Any],
) -> None:
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL),
        system_instruction=_INSTRUCTION,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(
            name="pedir_a_ian",
            description="Consulta datos personales o actuales, ejecuta una acción o encarga una tarea a la flota.",
            parameters_json_schema={"type": "object", "properties": {}},
            behavior=types.Behavior.NON_BLOCKING,
        ), *stage_tools()])],
    )
    client = genai.Client(api_key=container.settings.gemini_api_key)
    async with client.aio as aio, aio.live.connect(model=_MODEL, config=config) as live:
        await socket.send_json({"event": "ready", "model": _MODEL})
        await live.send_realtime_input(text="Saluda brevemente en español y espera a que el usuario hable.")
        utterance = ""
        input_text: list[str] = []
        output_text: list[str] = []
        turn_trace = _new_trace(session_id)
        audio_output = False
        usage: types.UsageMetadata | None = None
        send_lock = asyncio.Lock()
        response_jobs: dict[str, asyncio.Task] = {}
        cancelled: set[str] = set()
        handled: set[str] = set()

        def flush_turn(outcome: str) -> None:
            nonlocal turn_trace, usage, audio_output
            spoken = bool(input_text or output_text or audio_output)
            closing = outcome == "cierre de llamada"
            if not spoken and not closing:
                return  # what happened on screen waits for the turn it belongs to
            summary["turnos"] = summary.get("turnos", 0) + spoken
            if spoken:
                turn_trace.record_span(
                    name="live:audio_turn", kind="llm", agent="orchestrator", start_ms=0, model=_MODEL,
                    tokens_in=(usage.prompt_token_count or 0) if usage else 0,
                    tokens_out=(usage.response_token_count or 0) if usage else 0,
                    detail=outcome,
                )
                _export_voice_trace(
                    container, turn_trace, call_id=call_id, name="voice:turno",
                    user="".join(input_text), reply="".join(output_text), screen=stage.describe(),
                )
            elif turn_trace.finalize()["spans"]:
                _export_voice_trace(container, turn_trace, call_id=call_id, name="voice:pantalla", screen=stage.describe())
            input_text.clear()
            output_text.clear()
            usage = None
            audio_output = False
            turn_trace = _new_trace(session_id)

        async def send(payload: dict | bytes) -> None:
            async with send_lock:
                if isinstance(payload, bytes):
                    await socket.send_bytes(payload)
                else:
                    await socket.send_json(payload)

        def record(**span: Any) -> None:
            duration = span.pop("duration_ms", 0)
            turn_trace.record_span(
                agent="orchestrator", start_ms=max(0, turn_trace.elapsed_ms() - duration), duration_ms=duration, **span,
            )

        stage = LiveStage(container, hub, send, record)

        async def upload() -> None:
            while True:
                message = await socket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("text") == "end_audio":
                    await live.send_realtime_input(audio_stream_end=True)
                    continue
                if message.get("text"):
                    try:
                        note = json.loads(message["text"][:65536])
                    except ValueError:
                        continue
                    if isinstance(note, dict):
                        stage.on_client(note)
                    continue
                pcm = message.get("bytes")
                if pcm and len(pcm) <= 8192 and len(pcm) % 2 == 0:
                    await live.send_realtime_input(audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000"))

        async def respond(function_id: str, name: str, request: str, args: dict[str, Any]) -> None:
            if function_id in cancelled:
                return
            if name in STAGE_TOOL_NAMES:
                payload, aloud = await stage.handle(name, args)
                if function_id not in cancelled:
                    await live.send_tool_response(function_responses=[types.FunctionResponse(
                        id=function_id, name=name, response=payload,
                        scheduling=types.FunctionResponseScheduling.WHEN_IDLE if aloud else types.FunctionResponseScheduling.SILENT,
                    )])
                return
            if name != "pedir_a_ian" or not request:
                payload = {"estado": "Pide al usuario que repita la solicitud."}
            elif fleet_jobs:
                payload = {"estado": "Todavía hay una consulta en curso. Puedes seguir conversando."}
            else:
                trace = _new_trace(session_id)
                result = None
                loop = asyncio.get_running_loop()
                fleet_events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

                def on_event(event: dict[str, Any]) -> None:
                    if event.get("type") in {"artifact", "tool_start", "tool_end"}:
                        loop.call_soon_threadsafe(fleet_events.put_nowait, event)

                async def show_progress() -> None:
                    while True:
                        await stage.on_fleet_event(await fleet_events.get(), session_id)

                job = asyncio.create_task(asyncio.to_thread(
                    container.orchestrator.handle_user_message, session_id, request, on_event, allow_confirmation=False,
                ))
                fleet_jobs.add(job)

                def release(completed: asyncio.Task) -> None:
                    fleet_jobs.discard(completed)
                    if completed.cancelled():
                        return
                    failure = completed.exception()
                    trace.status = "error" if failure else "ok"
                    trace.record_span(
                        name="live:pedir_a_ian", kind="tool", agent="orchestrator", start_ms=0,
                        status=trace.status, detail=f"{type(failure).__name__}: {failure}" if failure else "",
                    )
                    _export_voice_trace(
                        container, trace, call_id=call_id, name="voice:delegación", user=request,
                        reply="" if failure else completed.result().reply,
                    )

                job.add_done_callback(release)
                progress: asyncio.Task | None = None
                try:
                    await send({"event": "working"})
                    progress = asyncio.create_task(show_progress())
                    result = await asyncio.shield(job)
                    await stage.show_result(result.visual_artifacts)
                except (WebSocketDisconnect, OSError):
                    return
                except Exception:
                    log.exception("Fleet call failed")
                finally:
                    if progress is not None:
                        progress.cancel()
                if result is None:
                    await send({"event": "work_error"})
                    payload = {"estado": "La consulta no se pudo completar."}
                else:
                    agent = next((name for name in reversed(result.agents_used) if name != "orchestrator"), "orchestrator")
                    await send({
                        "event": "result", "agent": agent, "confirmation": bool(result.pending_confirmations),
                        "interrupted": function_id in cancelled,
                    })
                    payload = {"respuesta": result.reply[:6000], "confirmacion_pendiente": bool(result.pending_confirmations),
                               "paneles": stage.describe()}
            if function_id not in cancelled:
                await live.send_tool_response(function_responses=[
                    types.FunctionResponse(
                        id=function_id, name=name, response=payload, scheduling=types.FunctionResponseScheduling.WHEN_IDLE,
                    ),
                ])

        async def download() -> None:
            nonlocal utterance, usage, audio_output
            while True:
                async for message in live.receive():
                    if message.usage_metadata is not None:
                        usage = message.usage_metadata
                    content = message.server_content
                    if content:
                        if content.interrupted:
                            flush_turn("interrumpido")
                            stage.ian_spoke()
                            utterance = ""
                            await send({"event": "interrupt"})
                        if content.input_transcription and content.input_transcription.text:
                            fragment = content.input_transcription.text
                            utterance = (utterance + fragment)[-2500:]
                            input_text.append(fragment)
                            stage.heard_user(fragment)
                            await send({"event": "user", "text": fragment})
                        if content.output_transcription and content.output_transcription.text:
                            output_text.append(content.output_transcription.text)
                            await send({"event": "ian", "text": content.output_transcription.text})
                    if message.data:
                        audio_output = True
                        turn_trace.mark_first_token()
                        await send(message.data)
                    if message.go_away:
                        await send({"event": "unavailable", "message": "La sesión de voz va a finalizar. Puedes volver a llamar."})
                        return
                    if message.tool_call_cancellation:
                        cancelled.update(message.tool_call_cancellation.ids or [])
                    if message.tool_call:
                        for function in message.tool_call.function_calls or []:
                            if not function.id or not function.name or function.id in handled:
                                continue
                            handled.add(function.id)
                            task = asyncio.create_task(
                                respond(function.id, function.name, utterance.strip(), dict(function.args or {})),
                            )
                            response_jobs[function.id] = task

                            def remove(done: asyncio.Task, call_id: str = function.id) -> None:
                                if response_jobs.get(call_id) is done:
                                    response_jobs.pop(call_id)
                                if not done.cancelled() and done.exception():
                                    log.warning("Live tool response failed: %s", type(done.exception()).__name__)

                            task.add_done_callback(remove)
                            if function.name not in STAGE_TOOL_NAMES:
                                utterance = ""
                    if content and content.turn_complete:
                        flush_turn("completado")
                        stage.ian_spoke()
                        utterance = ""
                        await send({"event": "turn_complete"})

        tasks = [asyncio.create_task(upload()), asyncio.create_task(download())]
        try:
            finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in finished:
                task.result()
        finally:
            pending = tasks + list(response_jobs.values())
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            flush_turn("cierre de llamada")
            summary.update(dispositivo=stage.device, pantalla=dict(stage.stats))
