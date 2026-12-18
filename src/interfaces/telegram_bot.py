"""Telegram long-polling interface strictly restricted to TELEGRAM_ALLOWED_USER_ID."""

from __future__ import annotations

import time
import asyncio
import base64
import io
import logging
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from src.core.stt import STT_FAILURE_REPLY, TranscriptionError, report_stt_failure
from src.agents.orchestrator import OrchestratorService
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import PendingConfirmationInfo
from src.core.tts import TTSProvider

logger = logging.getLogger(__name__)

_TELEGRAM_MSG_LIMIT = 4000
_MAX_AUDIO_BYTES = 15 * 1024 * 1024
_MAX_PHOTO_BYTES = 15 * 1024 * 1024


def _split_text(text: str, limit: int = _TELEGRAM_MSG_LIMIT) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        cut = remaining.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip("\n")
    return chunks


def _build_confirmation_keyboard(pending: list[PendingConfirmationInfo]) -> InlineKeyboardMarkup | None:
    if not pending:
        return None
    conf = pending[-1]
    if conf.action_type == "force_overlap":
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("⚠️ Ignorar solapamiento", callback_data=f"conf:force:{conf.confirmation_id}"),
                    InlineKeyboardButton("❌ Cancelar", callback_data=f"conf:no:{conf.confirmation_id}"),
                ]
            ]
        )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Confirmar", callback_data=f"conf:yes:{conf.confirmation_id}"),
                InlineKeyboardButton("❌ Cancelar", callback_data=f"conf:no:{conf.confirmation_id}"),
            ]
        ]
    )


class TelegramBotAdapter:
    """Thin Telegram adapter delegating all intelligence to `OrchestratorService`."""

    def __init__(
        self,
        *,
        settings: Settings,
        orchestrator: OrchestratorService,
        db: Database,
        tts_provider: TTSProvider | None = None,
    ) -> None:
        self.settings = settings
        self.orchestrator = orchestrator
        self.db = db
        self.tts_provider = tts_provider
        self.data_analysis_service: Any | None = None

    def _is_authorized(self, update: Update) -> bool:
        user = update.effective_user
        if user is None:
            return False
        if user.id != self.settings.telegram_allowed_user_id:
            logger.warning("Mensaje ignorado de usuario no autorizado: user_id=%s", user.id)
            return False
        return True

    def _session_id(self, update: Update) -> str:
        user = update.effective_user
        return f"telegram:{user.id}" if user else "telegram:unknown"

    async def _send_reply(
        self,
        update: Update,
        text: str,
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> None:
        chunks = _split_text(text)
        target_msg = update.effective_message
        if target_msg is None:
            return
        for idx, chunk in enumerate(chunks):
            markup = reply_markup if idx == len(chunks) - 1 else None
            await target_msg.reply_text(chunk, reply_markup=markup)

    async def _effective_tts_mode(self, session_id: str) -> str:
        override = await asyncio.to_thread(self.db.get_session_tts_mode, session_id)
        if override in {"auto", "on", "off"}:
            return override
        return self.settings.tts_mode if self.settings.tts_mode in {"auto", "on", "off"} else "auto"

    async def _maybe_send_tts(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        *,
        session_id: str,
        reply_text: str,
        input_was_voice: bool,
        agent_name: str | None = None,
    ) -> None:
        if self.tts_provider is None:
            return
        mode = await self._effective_tts_mode(session_id)
        if mode == "off" or (mode == "auto" and not input_was_voice):
            return

        target_msg = update.effective_message
        if target_msg is None:
            return

        try:
            await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.RECORD_VOICE)
            tts_res = await self.tts_provider.synthesize_async(reply_text, agent_name=agent_name)
            if not tts_res.audio_bytes:
                return
            bio = io.BytesIO(tts_res.audio_bytes)
            bio.name = tts_res.filename
            if tts_res.is_voice_note:
                await target_msg.reply_voice(voice=bio)
            else:
                await target_msg.reply_audio(audio=bio, title="Respuesta del Asistente")
        except Exception:
            logger.exception("Error sintetizando o enviando respuesta de voz TTS")

    async def _send_visual_artifacts(self, update: Update, artifacts: list) -> None:
        target_msg = update.effective_message
        if target_msg is None or not artifacts:
            return
        for art in artifacts:
            try:
                spec = getattr(art, "spec", None) or {}
                if isinstance(spec, dict) and spec.get("type") == "analysis":
                    payload = spec.get("payload") or {}
                    kpis = " · ".join(
                        f"{k.get('label')}: {k.get('value')}{(' ' + k['unit']) if k.get('unit') else ''}"
                        for k in (payload.get("kpis") or [])[:4]
                    )
                    caption = f"📊 {art.title}" + (f"\n{kpis}" if kpis else "")
                    pngs = [p for p in [art.png_b64, *(payload.get("telegram_pngs") or [])] if p]
                    for i, png in enumerate(pngs[:6]):
                        bio = io.BytesIO(base64.b64decode(png))
                        bio.name = f"{art.artifact_id}_{i}.png"
                        await target_msg.reply_photo(photo=bio, caption=caption[:1000] if i == 0 else None)
                    continue
                if getattr(art, "kind", "") == "audio" and spec.get("audio_b64"):
                    bio = io.BytesIO(base64.b64decode(spec["audio_b64"]))
                    bio.name = f"{art.artifact_id}.mp3"
                    await target_msg.reply_audio(
                        audio=bio, title=str(spec.get("text") or art.title)[:60], caption=art.title[:1000]
                    )
                elif getattr(art, "png_b64", None):
                    bio = io.BytesIO(base64.b64decode(art.png_b64))
                    bio.name = f"{art.artifact_id}.png"
                    caption = f"{art.title}\n{art.summary}".strip()[:1000]
                    await target_msg.reply_photo(photo=bio, caption=caption or None)
                elif getattr(art, "svg", None):
                    bio = io.BytesIO(art.svg.encode("utf-8"))
                    bio.name = f"{art.artifact_id}.svg"
                    await target_msg.reply_document(document=bio, caption=art.title[:1000])
            except Exception:
                logger.exception("Error enviando artefacto visual a Telegram")

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        msg = (
            "🤖 *Flota de Agentes Personales lista*\n\n"
            "Soy Ian. Yo mismo llevo tu agenda y correo, notas y recordatorios, finanzas, memoria, música y entrenos.\n"
            "Para trabajos largos tengo a mi equipo:\n"
            "• 📊 *Natalia (datos):* análisis y gráficas a medida.\n"
            "• 🧭 *Elias (navegante):* busca vuelos, hoteles y compras en webs reales y para antes de pagar.\n"
            "• 🛠️ *Valencia (programación):* explica el código y lanza tareas en ramas aisladas con tests, PR y CI.\n"
            "• ⏰ *Programación:* dime 'todos los días a las 8…' y un agente se activará solo.\n\n"
            "Comandos: /help, /status, /pendientes, /gasto, /memoria, /aprender, /voz, /clear"
        )
        await update.effective_message.reply_text(msg, parse_mode="Markdown")

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        msg = (
            "Ejemplos de lo que puedes pedirme:\n"
            "• \"¿Qué tengo en mi calendario esta semana?\"\n"
            "• \"Agenda una reunión mañana de 16:00 a 17:00\"\n"
            "• \"Elimina el evento de comida con Marta\"\n"
            "• \"Resume mis gastos de este mes por categoría\"\n"
            "• \"Guarda una idea en el proyecto de Agentes sobre usar SQLite\"\n"
            "• \"¿Qué notas tengo sobre Finanzas?\"\n"
            "• \"¿Qué archivos tiene el repositorio y cuáles fueron los últimos cambios?\"\n\n"
            "/status — Ver modelo activo, modo simulador y últimas ejecuciones.\n"
            "/pendientes — Ver y aprobar todo lo que espera tu confirmación (web, Telegram o tareas programadas).\n"
            "/deshacer — Ver y deshacer lo último que hice (evento, recordatorio, gasto, nota).\n"
            "/permisos — Dejar que haga sin preguntar cosas reversibles concretas, por tiempo limitado.\n"
            "/gasto — Gasto estimado en modelos hoy por agente y presupuesto diario.\n"
            "/memoria — Ver preferencias aprendidas activas.\n"
            "/aprender — Analizar el chat reciente y guardar nuevas preferencias.\n"
            "/voz [auto|on|off] — Configurar respuestas en audio (TTS).\n"
            "/clear — Reiniciar el contexto conversacional manteniendo el log en SQLite."
        )
        await self._send_reply(update, msg)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        session_id = self._session_id(update)
        activity = await asyncio.to_thread(self.db.get_recent_activity, session_id, 5)
        llm_mode = "MockLLM ($0)" if self.settings.use_mock_llm else f"Google GenAI ({self.settings.orchestrator_model})"
        google_mode = "Simulador (USE_MOCK_GOOGLE=true)" if self.settings.use_mock_google else "Google API Real"

        lines = [
            f"Estado del sistema:",
            f"• LLM: {llm_mode}",
            f"• Google Calendar/Sheets: {google_mode}",
            f"• Tokens acumulados sesión: {activity['total_input_tokens']} in / {activity['total_output_tokens']} out",
            "",
            "Últimas herramientas ejecutadas:",
        ]
        if not activity["tool_calls"]:
            lines.append("• (ninguna todavía)")
        else:
            for item in activity["tool_calls"]:
                lines.append(f"• [{item['agent_name']}] {item['tool_name']} -> {item['status']}")
        await self._send_reply(update, "\n".join(lines))

    async def cmd_gasto(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Estimated LLM spend today, per agent, against DAILY_BUDGET_USD."""
        if not self._is_authorized(update):
            return
        from src.core.budget import BudgetGuard, format_budget_report

        guard = BudgetGuard(
            self.db,
            daily_budget_usd=getattr(self.settings, "daily_budget_usd", 0.0),
            timezone_name=getattr(self.settings, "timezone", "Europe/Madrid"),
        )
        snap = await asyncio.to_thread(guard.spend_today, use_cache=False)
        await self._send_reply(update, format_budget_report(snap))

    async def cmd_deshacer(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """`/deshacer` lists what Ian did that can be undone; `/deshacer 12` undoes action 12."""
        if not self._is_authorized(update):
            return
        log = getattr(self.db, "action_log", None)
        undo = getattr(self.db, "undo_service", None)
        if log is None or undo is None:
            await self._send_reply(update, "El registro de acciones no está activo.")
            return
        arg = (context.args[0] if context.args else "").strip().lstrip("#")
        if arg.isdigit():
            res = await asyncio.to_thread(undo.undo, int(arg))
            await self._send_reply(update, ("↩️ " if res.get("status") == "undone" else "⚠️ ") + str(res.get("message")))
            return
        rows = await asyncio.to_thread(log.list_recent, limit=6, undoable_only=True)
        if not rows:
            await self._send_reply(update, "No hay nada reciente que pueda deshacer.")
            return
        lines = ["↩️ Esto es lo último que puedo deshacer (usa /deshacer <número>):"]
        for r in rows:
            label = (r.get("inverse") or {}).get("label", r["tool"])
            lines.append(f"#{r['id']} · {str(r['created_at'])[:16].replace('T', ' ')} · {r['tool']} → {label}")
        await self._send_reply(update, "\n".join(lines))

    async def cmd_permisos(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Standing grants (only the user can create them): `/permisos`, `/permisos dar <tool> [días] [máx/día]`,
        `/permisos quitar <id>`."""
        if not self._is_authorized(update):
            return
        from src.core.standing_grants import grantable_tools

        grants = getattr(self.db, "standing_grants", None)
        if grants is None:
            await self._send_reply(update, "Los permisos permanentes no están activos.")
            return
        args = [a.strip() for a in (context.args or [])]
        if args and args[0].lower() in {"dar", "añadir", "anadir"} and len(args) >= 2:
            days = float(args[2]) if len(args) > 2 and args[2].replace(".", "", 1).isdigit() else 7
            per_day = int(args[3]) if len(args) > 3 and args[3].isdigit() else 10
            res = await asyncio.to_thread(grants.create, args[1], days=days, max_per_day=per_day)
            if res.get("status") == "ok":
                g = res["grant"]
                msg = f"✅ Permiso #{g['id']}: `{g['tool']}` sin preguntar hasta {g['expires_at'][:16]} (máx. {g['max_per_day']}/día)."
            else:
                msg = f"⚠️ {res.get('message')}"
            await self._send_reply(update, msg)
            return
        if args and args[0].lower() in {"quitar", "revocar", "borrar"} and len(args) >= 2 and args[1].lstrip("#").isdigit():
            ok = await asyncio.to_thread(grants.revoke, int(args[1].lstrip("#")))
            await self._send_reply(update, "✅ Permiso revocado." if ok else "⚠️ No existe o ya estaba revocado.")
            return
        active = await asyncio.to_thread(grants.list)
        lines = ["🔑 Permisos permanentes activos:" if active else "🔑 No tienes permisos permanentes activos."]
        for g in active:
            lines.append(f"#{g['id']} · {g['tool']} · hasta {g['expires_at'][:16]} · {g['uses_total']} usos")
        lines.append("")
        lines.append("Dar uno: /permisos dar <herramienta> [días] [máx/día]. Quitarlo: /permisos quitar <id>.")
        lines.append("Admiten permiso: " + ", ".join(grantable_tools()) + ". Nunca correo, borrar eventos ni despliegues.")
        await self._send_reply(update, "\n".join(lines))

    async def cmd_pendientes(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Unified approval inbox: list every pending action (any channel) with its buttons."""
        if not self._is_authorized(update):
            return

        def _load() -> list[dict[str, Any]]:
            self.db.expire_stale_confirmations(getattr(self.settings, "confirmation_ttl_hours", 24))
            return self.db.list_pending_confirmations(limit=10)

        rows = await asyncio.to_thread(_load)
        if not rows:
            await self._send_reply(update, "✅ No hay nada pendiente de aprobar.")
            return
        await self._send_reply(
            update,
            f"📥 {len(rows)} acción(es) esperando tu aprobación "
            f"(caducan a las {getattr(self.settings, 'confirmation_ttl_hours', 24)} h):",
        )
        for row in reversed(rows):
            info = PendingConfirmationInfo(
                confirmation_id=int(row["id"]),
                action_type=str(row["action_type"]),
                summary_text=str(row["summary_text"]),
            )
            await self._send_reply(
                update,
                f"#{row['id']} · {row['summary_text']}",
                reply_markup=_build_confirmation_keyboard([info]),
            )

    async def cmd_clear(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        session_id = self._session_id(update)
        deleted = await asyncio.to_thread(self.db.clear_session_messages, session_id)
        await self._send_reply(update, f"Contexto de conversación limpiado ({deleted} mensajes archivados).")

    async def cmd_memoria(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        if self.orchestrator.memory_store is None:
            await self._send_reply(update, "Memoria de preferencias no disponible.")
            return
        data = await asyncio.to_thread(self.orchestrator.memory_store.list_active_preferences)
        prefs = data.get("preferences", [])
        if not prefs:
            await self._send_reply(
                update,
                "Todavía no hay preferencias aprendidas activas.\n"
                "Dime tus preferencias hablando normal o usa /aprender para revisar el chat reciente.",
            )
            return
        lines = ["🧠 Preferencias activas aprendidas (sincronizadas en `_ian/Sistema/Preferencias_Agentes.md`):"]
        for p in prefs:
            lines.append(f"• [{p['scope']}:{p['pref_key']}] {p['rule_text']}")
        await self._send_reply(update, "\n".join(lines))

    async def cmd_aprender(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        session_id = self._session_id(update)
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
        res = await asyncio.to_thread(self.orchestrator.learn_from_recent_chat, session_id)
        await self._send_reply(update, f"🧠 Revisión de aprendizaje completada:\n{res.reply}")

    async def cmd_voz(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        session_id = self._session_id(update)
        args = getattr(context, "args", None) or []
        if not args:
            current = await self._effective_tts_mode(session_id)
            await self._send_reply(
                update,
                f"🔊 Modo de voz (TTS) actual: **{current}** (voz: `{self.settings.tts_voice}`).\n"
                "Usa `/voz auto` (audio solo si mandas voz), `/voz on` (siempre) o `/voz off` (desactivado).",
            )
            return

        requested = args[0].strip().lower()
        if requested not in {"auto", "on", "off"}:
            await self._send_reply(update, "Valor no válido. Usa: `/voz auto`, `/voz on` o `/voz off`.")
            return
        await asyncio.to_thread(self.db.set_session_tts_mode, session_id, requested)
        await self._send_reply(update, f"🔊 Modo de voz (TTS) actualizado a: **{requested}**.")

    async def cmd_cuota(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        args = getattr(context, "args", None) or []
        if args and args[0].strip().lower() in {"auto", "gratis", "free", "barato"}:
            target_keys = ["orchestrator", *self.orchestrator.specialists.keys()]
            agent_map = {k: "auto" for k in target_keys}
            self.orchestrator.orchestrator_model = "auto"
            for sp in self.orchestrator.specialists.values():
                sp.model_name = "auto"
            await asyncio.to_thread(
                self.db.set_runtime_settings,
                {"orchestrator_model": "auto", "specialist_model": "auto", "agent_models": agent_map},
            )
            await self._send_reply(
                update,
                "⚡ Toda la flota pasó a modo **auto** (el router elegirá antes de cada turno el mejor modelo gratuito/barato con cuota viva).",
            )
            return

        quota_fn = getattr(self.orchestrator.llm_client, "get_quota_snapshot", None)
        snap = quota_fn() if callable(quota_fn) else None
        if not snap:
            await self._send_reply(update, f"Modelo activo: `{self.orchestrator.orchestrator_model}` (sin router de cuota).")
            return

        lines = [
            f"📊 **Salud y Cuota en vivo** (Recomendado ahora: `{snap['recommended_model']}`)",
            f"• Modo presión: {'⚠️ Sí' if snap.get('under_pressure') else '✅ Normal'}",
        ]
        for m in snap.get("models", [])[:10]:
            st = m["status"]
            icon = "✅" if st == "healthy" else ("⏳" if st in {"rpm_cooldown", "overloaded_503"} else ("🚫" if st in {"daily_exhausted", "retired_404"} else "⚪"))
            extra = f" ({m['cooldown_remaining_sec']}s)" if m.get("cooldown_remaining_sec") else ""
            lines.append(f"{icon} `{m['id']}` — {st}{extra} [{m['tier']}] · {m.get('calls_today', 0)} hoy")
        lines.append("\nUsa `/cuota auto` para poner toda la flota en modo **Auto Inteligente**.")
        await self._send_reply(update, "\n".join(lines))

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        if not update.message or not update.message.text:
            return

        session_id = self._session_id(update)
        user_text = update.message.text

        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

        try:
            result = await asyncio.to_thread(self.orchestrator.handle_user_message, session_id, user_text)
        except Exception as exc:
            logger.exception("Error procesando mensaje en Orquestador")
            await self._send_reply(update, f"⚠️ Error interno procesando tu petición: {exc}")
            return

        keyboard = _build_confirmation_keyboard(result.pending_confirmations)
        await self._send_reply(update, result.reply, reply_markup=keyboard)
        await self._send_visual_artifacts(update, getattr(result, "visual_artifacts", []))
        primary_agent = next((a for a in reversed(result.agents_used) if a != "orchestrator"), "orchestrator")
        await self._maybe_send_tts(
            update,
            context,
            session_id=session_id,
            reply_text=result.reply,
            input_was_voice=False,
            agent_name=primary_agent,
        )

    async def handle_location(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """A shared Telegram location (📎 → Ubicación) updates Javi's current city and time zone."""
        if not self._is_authorized(update):
            return
        msg = update.message or update.edited_message
        if not msg or not msg.location:
            return
        from src.core.user_location import update_from_coordinates

        loc = await asyncio.to_thread(
            update_from_coordinates, msg.location.latitude, msg.location.longitude, source="telegram"
        )
        if update.message is None:
            return  # live-location updates: refresh silently
        if loc:
            await self._send_reply(
                update, f"📍 Apuntado: estás en {loc.get('city')} (hora local {loc.get('timezone') or 'sin cambios'})."
            )
        else:
            await self._send_reply(update, "⚠️ No he podido leer esa ubicación.")

    async def handle_voice_or_audio(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        if not update.message:
            return

        voice_or_audio = update.message.voice or update.message.audio
        if voice_or_audio is None:
            return

        file_size = getattr(voice_or_audio, "file_size", None) or 0
        if file_size > _MAX_AUDIO_BYTES:
            await self._send_reply(update, "⚠️ El audio supera el límite de 15 MB.")
            return

        mime_type = getattr(voice_or_audio, "mime_type", None) or "audio/ogg"
        caption = update.message.caption or ""
        session_id = self._session_id(update)

        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

        stt_t0 = time.perf_counter()
        try:
            tg_file = await context.bot.get_file(voice_or_audio.file_id)
            raw_bytes = bytes(await tg_file.download_as_bytearray())
            transcript, result = await asyncio.to_thread(
                self.orchestrator.handle_user_audio,
                session_id,
                raw_bytes,
                mime_type,
                caption,
            )
        except TranscriptionError as exc:
            logger.warning("STT falló para la nota de voz de %s: %s", session_id, exc)
            report_stt_failure(
                getattr(self.orchestrator, "trace_exporter", None),
                session_id=session_id,
                error=exc,
                duration_ms=int((time.perf_counter() - stt_t0) * 1000),
            )
            await self._send_reply(update, f"⚠️ {STT_FAILURE_REPLY}")
            return
        except Exception:
            logger.exception("Error procesando audio en STT/Orquestador")
            await self._send_reply(
                update, "⚠️ He entendido tu nota de voz pero algo falló al procesarla. Inténtalo otra vez en un momento."
            )
            return

        keyboard = _build_confirmation_keyboard(result.pending_confirmations)
        if transcript:
            full_reply = f"🎙️ «{transcript}»\n\n{result.reply}"
        else:
            full_reply = result.reply
        await self._send_reply(update, full_reply, reply_markup=keyboard)
        await self._send_visual_artifacts(update, getattr(result, "visual_artifacts", []))
        primary_agent = next((a for a in reversed(result.agents_used) if a != "orchestrator"), "orchestrator")
        await self._maybe_send_tts(
            update,
            context,
            session_id=session_id,
            reply_text=result.reply,
            input_was_voice=True,
            agent_name=primary_agent,
        )

    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or not update.message:
            return
        file_obj = None
        mime_type = "image/jpeg"
        original_name = "foto_telegram.jpg"
        file_size = 0
        if update.message.photo:
            best = update.message.photo[-1]
            file_obj = best
            file_size = getattr(best, "file_size", None) or 0
        elif update.message.document and (getattr(update.message.document, "mime_type", "") or "").startswith("image/"):
            file_obj = update.message.document
            mime_type = update.message.document.mime_type or "image/jpeg"
            original_name = update.message.document.file_name or "imagen_telegram.jpg"
            file_size = getattr(update.message.document, "file_size", None) or 0

        if file_obj is None:
            return
        if file_size > _MAX_PHOTO_BYTES:
            await self._send_reply(update, "⚠️ La imagen supera el límite de 15 MB.")
            return

        caption = update.message.caption or ""
        session_id = self._session_id(update)
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)

        try:
            tg_file = await context.bot.get_file(file_obj.file_id)
            raw_bytes = bytes(await tg_file.download_as_bytearray())
            _staged, result = await asyncio.to_thread(
                self.orchestrator.handle_user_media,
                session_id=session_id,
                raw_bytes=raw_bytes,
                mime_type=mime_type,
                original_name=original_name,
                kind="image",
                caption=caption,
            )
        except Exception as exc:
            logger.exception("Error procesando imagen en Telegram")
            await self._send_reply(update, f"⚠️ Error procesando la imagen: {exc}")
            return

        keyboard = _build_confirmation_keyboard(result.pending_confirmations)
        await self._send_reply(update, result.reply, reply_markup=keyboard)
        await self._send_visual_artifacts(update, getattr(result, "visual_artifacts", []))

    async def handle_data_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """CSV / Excel / JSON documents → dataset for Natalia (Analista de datos)."""
        from src.tools.data_analysis import dataset_prompt, is_data_file

        if not self._is_authorized(update) or not update.message or not update.message.document:
            return
        doc = update.message.document
        name = doc.file_name or "datos.csv"
        svc = self.data_analysis_service
        if svc is None or not is_data_file(name, doc.mime_type or ""):
            await self._send_reply(update, "Puedo analizar archivos CSV, TSV, Excel o JSON. Este formato no lo leo todavía.")
            return
        if (doc.file_size or 0) > _MAX_PHOTO_BYTES:
            await self._send_reply(update, "⚠️ El archivo supera el límite de 15 MB.")
            return
        session_id = self._session_id(update)
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
        try:
            tg_file = await context.bot.get_file(doc.file_id)
            raw = bytes(await tg_file.download_as_bytearray())
            meta = await asyncio.to_thread(svc.create_from_file, raw, name, session_id=session_id)
            result = await asyncio.to_thread(
                self.orchestrator.handle_user_message, session_id, dataset_prompt(meta, name, update.message.caption or "")
            )
        except Exception as exc:
            logger.exception("Error procesando dataset en Telegram")
            await self._send_reply(update, f"⚠️ No he podido analizar el archivo: {str(exc)[:200]}")
            return
        keyboard = _build_confirmation_keyboard(result.pending_confirmations)
        await self._send_reply(update, result.reply, reply_markup=keyboard)
        await self._send_visual_artifacts(update, getattr(result, "visual_artifacts", []))

    async def handle_confirmation_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update):
            return
        query = update.callback_query
        if not query or not query.data:
            return
        await query.answer()

        parts = query.data.split(":")
        if len(parts) != 3 or parts[0] != "conf":
            return

        approve = parts[1] in {"yes", "force"}
        allow_overlap = parts[1] == "force"
        try:
            confirmation_id = int(parts[2])
        except ValueError:
            return

        session_id = self._session_id(update)
        result = await asyncio.to_thread(
            self.orchestrator.resolve_confirmation,
            session_id=session_id,
            confirmation_id=confirmation_id,
            approve=approve,
            allow_overlap=allow_overlap,
        )
        await query.edit_message_reply_markup(reply_markup=None)
        keyboard = _build_confirmation_keyboard(result.pending_confirmations)
        await self._send_reply(update, result.reply, reply_markup=keyboard)
        await self._send_visual_artifacts(update, getattr(result, "visual_artifacts", []))
        primary_agent = next((a for a in reversed(result.agents_used) if a != "orchestrator"), "orchestrator")
        await self._maybe_send_tts(
            update,
            context,
            session_id=session_id,
            reply_text=result.reply,
            input_was_voice=False,
            agent_name=primary_agent,
        )

    def build_application(self) -> Application:
        """Build and configure the async Telegram Application."""
        application = Application.builder().token(self.settings.telegram_bot_token).build()

        application.add_handler(CommandHandler("start", self.cmd_start))
        application.add_handler(CommandHandler("help", self.cmd_help))
        application.add_handler(CommandHandler("status", self.cmd_status))
        application.add_handler(CommandHandler("memoria", self.cmd_memoria))
        application.add_handler(CommandHandler("aprender", self.cmd_aprender))
        application.add_handler(CommandHandler("voz", self.cmd_voz))
        application.add_handler(CommandHandler("cuota", self.cmd_cuota))
        application.add_handler(CommandHandler("pendientes", self.cmd_pendientes))
        application.add_handler(CommandHandler("deshacer", self.cmd_deshacer))
        application.add_handler(CommandHandler("permisos", self.cmd_permisos))
        application.add_handler(CommandHandler("gasto", self.cmd_gasto))
        application.add_handler(CommandHandler("clear", self.cmd_clear))
        application.add_handler(CallbackQueryHandler(self.handle_confirmation_callback, pattern=r"^conf:(yes|no|force):\d+$"))
        application.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, self.handle_photo))
        application.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, self.handle_voice_or_audio))
        application.add_handler(MessageHandler(filters.LOCATION, self.handle_location))
        application.add_handler(MessageHandler(filters.Document.ALL & ~filters.Document.IMAGE, self.handle_data_document))
        application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_message))
        return application

    def run(self) -> None:
        """Start Telegram bot in blocking long-polling mode (no open ports)."""
        application = self.build_application()
        logger.info(
            "Bot de Telegram iniciado en long-polling (usuario permitido=%s, mock_google=%s, mock_llm=%s)",
            self.settings.telegram_allowed_user_id,
            self.settings.use_mock_google,
            self.settings.use_mock_llm,
        )
        application.run_polling(allowed_updates=Update.ALL_TYPES)
