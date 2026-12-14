"""Web Push (VAPID) for the installed web app: the iPhone home-screen shortcut gets real notifications.

Every row written to the web inbox (``Database.create_notification``) is pushed to the subscribed
devices. Keys are generated once and kept in ``<data_dir>/vapid.json``.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
from pathlib import Path
from typing import Any

from src.core.database import Database

logger = logging.getLogger(__name__)

# Apple rejects VAPID subjects that point at localhost; any well-formed mailto works.
DEFAULT_SUBJECT = "mailto:ian@example.com"
PUSH_TTL_SECONDS = 12 * 60 * 60
_BODY_MAX_CHARS = 300


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class PushService:
    def __init__(self, db: Database, data_dir: Path | str, subject: str = DEFAULT_SUBJECT) -> None:
        self.db = db
        self.subject = subject or DEFAULT_SUBJECT
        self._keys_path = Path(data_dir) / "vapid.json"
        self._lock = threading.Lock()
        self._vapid: Any = None
        self._public_key = ""
        self.db.ensure_schema(
            """
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                endpoint TEXT PRIMARY KEY,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                user_agent TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
            );
            """
        )

    # --- keys -------------------------------------------------------------------------------

    def _load_keys(self) -> None:
        if self._vapid is not None:
            return
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from py_vapid import Vapid02

        with self._lock:
            if self._vapid is not None:
                return
            if self._keys_path.exists():
                pem = json.loads(self._keys_path.read_text())["private_pem"].encode()
                private_key = serialization.load_pem_private_key(pem, password=None)
            else:
                private_key = ec.generate_private_key(ec.SECP256R1())
                pem = private_key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
                self._keys_path.parent.mkdir(parents=True, exist_ok=True)
                self._keys_path.write_text(json.dumps({"private_pem": pem.decode()}))
                self._keys_path.chmod(0o600)
                logger.info("Claves VAPID generadas en %s", self._keys_path)
            raw_public = private_key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
            self._public_key = _b64url(raw_public)
            self._vapid = Vapid02(private_key=private_key)

    @property
    def public_key(self) -> str:
        self._load_keys()
        return self._public_key

    # --- subscriptions ----------------------------------------------------------------------

    def subscribe(self, subscription: dict[str, Any], user_agent: str = "") -> None:
        endpoint = str(subscription.get("endpoint") or "").strip()
        keys = subscription.get("keys") or {}
        p256dh, auth = str(keys.get("p256dh") or ""), str(keys.get("auth") or "")
        if not endpoint.startswith("https://") or not p256dh or not auth:
            raise ValueError("Suscripción push no válida.")
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO push_subscriptions (endpoint, p256dh, auth, user_agent) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(endpoint) DO UPDATE SET p256dh = excluded.p256dh, auth = excluded.auth, "
                "user_agent = excluded.user_agent",
                (endpoint, p256dh, auth, user_agent[:300]),
            )

    def unsubscribe(self, endpoint: str) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))

    def subscriptions(self) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT endpoint, p256dh, auth, user_agent, created_at FROM push_subscriptions").fetchall()
        return [dict(r) for r in rows]

    def has_subscription(self, endpoint: str) -> bool:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT 1 FROM push_subscriptions WHERE endpoint = ?", (endpoint,)).fetchone()
        return row is not None

    # --- sending ----------------------------------------------------------------------------

    def send(self, title: str, body: str, *, url: str = "/", tag: str = "") -> dict[str, int]:
        """Push to every subscribed device. Blocking: call from a worker thread."""
        from pywebpush import WebPushException, webpush

        subs = self.subscriptions()
        if not subs:
            return {"sent": 0, "removed": 0, "failed": 0}
        self._load_keys()
        payload = json.dumps(
            {"title": title.strip()[:120] or "Ian", "body": body.strip()[:_BODY_MAX_CHARS], "url": url, "tag": tag},
            ensure_ascii=False,
        )
        sent = removed = failed = 0
        for sub in subs:
            info = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}}
            try:
                webpush(
                    info,
                    data=payload,
                    vapid_private_key=self._vapid,
                    vapid_claims={"sub": self.subject},
                    ttl=PUSH_TTL_SECONDS,
                    timeout=10,
                )
                sent += 1
            except WebPushException as exc:
                status = getattr(exc.response, "status_code", None)
                if status in (404, 410):
                    self.unsubscribe(sub["endpoint"])
                    removed += 1
                else:
                    failed += 1
                    logger.warning("Push fallido (%s): %s", status, exc)
            except Exception:  # noqa: BLE001 - one bad device must not stop the rest
                failed += 1
                logger.exception("Push fallido")
        return {"sent": sent, "removed": removed, "failed": failed}

    def notify_async(self, notification: dict[str, Any]) -> None:
        """Inbox listener: push a freshly created notification without blocking the caller."""
        title = str(notification.get("title") or "Ian")
        body = str(notification.get("body") or "")
        tag = f"notif-{notification.get('id', '')}"
        threading.Thread(
            target=self._send_quietly, args=(title, body, tag), name="web-push", daemon=True
        ).start()

    def _send_quietly(self, title: str, body: str, tag: str) -> None:
        try:
            self.send(title, body, url="/#/chat?avisos=1", tag=tag)
        except Exception:  # noqa: BLE001
            logger.exception("No se pudo enviar la notificación push")
