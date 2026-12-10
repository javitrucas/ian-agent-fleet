"""Temporary media staging inbox (images & audio) with 24h TTL cleanup and session context."""

from __future__ import annotations

import json
import logging
import mimetypes
import re
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

MediaKind = Literal["image", "audio"]

_DEFAULT_TTL_HOURS = 24
_MAX_RECENT_PER_SESSION = 5


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _slugify(text: str, max_len: int = 42) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (cleaned[:max_len].strip("-")) or "adjunto"


def _guess_extension(mime_type: str, original_name: str, kind: MediaKind) -> str:
    ext = Path(original_name or "").suffix.lower()
    if ext and len(ext) <= 8:
        return ext
    guessed = mimetypes.guess_extension((mime_type or "").split(";")[0].strip())
    if guessed:
        return guessed
    return ".jpg" if kind == "image" else ".ogg"


@dataclass
class StagedMediaItem:
    media_id: str
    session_id: str
    kind: MediaKind
    mime_type: str
    original_name: str
    temp_path: str
    timestamp: str
    ai_summary_or_transcript: str = ""
    size_bytes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> StagedMediaItem:
        return cls(
            media_id=str(raw["media_id"]),
            session_id=str(raw["session_id"]),
            kind="audio" if raw.get("kind") == "audio" else "image",
            mime_type=str(raw.get("mime_type") or "application/octet-stream"),
            original_name=str(raw.get("original_name") or "adjunto"),
            temp_path=str(raw["temp_path"]),
            timestamp=str(raw["timestamp"]),
            ai_summary_or_transcript=str(raw.get("ai_summary_or_transcript") or ""),
            size_bytes=int(raw.get("size_bytes") or 0),
        )


class MediaStagingService:
    """Thread-safe staging inbox in `data/media_staging/` keeping last 5 items/session and pruning > 24h."""

    def __init__(
        self,
        staging_dir: Path | str = Path("data/media_staging"),
        *,
        ttl_hours: int = _DEFAULT_TTL_HOURS,
        max_per_session: int = _MAX_RECENT_PER_SESSION,
    ) -> None:
        self.staging_dir = Path(staging_dir)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.staging_dir / "index.json"
        self.ttl_hours = max(1, int(ttl_hours))
        self.max_per_session = max(1, int(max_per_session))
        self._lock = threading.Lock()
        self._items: dict[str, StagedMediaItem] = {}
        self._load_index()
        self.cleanup_expired()

    def _load_index(self) -> None:
        if not self.index_path.exists():
            return
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for mid, entry in raw.items():
                    if isinstance(entry, dict) and Path(str(entry.get("temp_path") or "")).exists():
                        self._items[str(mid)] = StagedMediaItem.from_dict(entry)
        except Exception:
            logger.warning("No se pudo cargar index.json de media_staging; iniciando limpio.")

    def _save_index_locked(self) -> None:
        payload = {mid: item.to_dict() for mid, item in self._items.items()}
        self.index_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def stage_media(
        self,
        *,
        session_id: str,
        raw_bytes: bytes,
        kind: MediaKind,
        mime_type: str,
        original_name: str = "",
        ai_summary_or_transcript: str = "",
    ) -> StagedMediaItem:
        if not raw_bytes:
            raise ValueError("Archivo multimedia vacío.")
        self.cleanup_expired()

        media_id = f"med_{uuid.uuid4().hex[:10]}"
        ext = _guess_extension(mime_type, original_name, kind)
        clean_name = (original_name or f"{kind}{ext}").strip()
        slug = _slugify(Path(clean_name).stem)
        dest_file = self.staging_dir / f"{media_id}_{slug}{ext}"
        dest_file.write_bytes(raw_bytes)

        item = StagedMediaItem(
            media_id=media_id,
            session_id=session_id,
            kind=kind,
            mime_type=(mime_type or "application/octet-stream").split(";")[0].strip(),
            original_name=clean_name,
            temp_path=str(dest_file),
            timestamp=_now_utc().isoformat(),
            ai_summary_or_transcript=(ai_summary_or_transcript or "").strip(),
            size_bytes=len(raw_bytes),
        )

        with self._lock:
            self._items[media_id] = item
            # Keep only the most recent `max_per_session` items per session (delete older staged files)
            session_items = sorted(
                [i for i in self._items.values() if i.session_id == session_id],
                key=lambda i: i.timestamp,
                reverse=True,
            )
            for extra in session_items[self.max_per_session :]:
                self._items.pop(extra.media_id, None)
                try:
                    Path(extra.temp_path).unlink(missing_ok=True)
                except OSError:
                    pass
            self._save_index_locked()
        return item

    def update_summary(self, media_id: str, summary_or_transcript: str) -> StagedMediaItem | None:
        with self._lock:
            item = self._items.get(media_id)
            if item is None:
                return None
            item.ai_summary_or_transcript = (summary_or_transcript or "").strip()
            self._save_index_locked()
            return item

    def get_media(self, media_id: str) -> StagedMediaItem | None:
        self.cleanup_expired()
        with self._lock:
            item = self._items.get((media_id or "").strip())
            if item is None or not Path(item.temp_path).exists():
                return None
            return item

    def list_recent(self, session_id: str, limit: int | None = None) -> list[StagedMediaItem]:
        self.cleanup_expired()
        cap = limit or self.max_per_session
        with self._lock:
            items = [
                i
                for i in self._items.values()
                if i.session_id == session_id and Path(i.temp_path).exists()
            ]
        items.sort(key=lambda i: i.timestamp, reverse=True)
        return items[:cap]

    def format_prompt_context(self, session_id: str) -> str:
        recent = self.list_recent(session_id)
        if not recent:
            return ""
        lines = [
            "ADJUNTOS RECIENTES EN BUZÓN TEMPORAL (`media_staging`, disponibles para `attach_media_to_note` si el usuario pide guardarlos en Obsidian):"
        ]
        for idx, item in enumerate(recent, start=1):
            desc = (item.ai_summary_or_transcript or "Sin resumen")[:240]
            lines.append(
                f"{idx}. media_id=`{item.media_id}` · tipo={item.kind} · archivo=`{item.original_name}` · resumen/transcripción: {desc}"
            )
        return "\n".join(lines)

    def cleanup_expired(self, now: datetime | None = None) -> int:
        ref = now or _now_utc()
        cutoff = ref - timedelta(hours=self.ttl_hours)
        removed = 0
        with self._lock:
            expired_ids: list[str] = []
            for mid, item in self._items.items():
                try:
                    ts = datetime.fromisoformat(item.timestamp.replace("Z", "+00:00"))
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=timezone.utc)
                except ValueError:
                    ts = cutoff - timedelta(seconds=1)
                if ts < cutoff or not Path(item.temp_path).exists():
                    expired_ids.append(mid)
            for mid in expired_ids:
                item = self._items.pop(mid, None)
                if item is not None:
                    try:
                        Path(item.temp_path).unlink(missing_ok=True)
                    except OSError:
                        pass
                removed += 1
            if removed:
                self._save_index_locked()
        return removed
