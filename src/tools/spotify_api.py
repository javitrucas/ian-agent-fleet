"""Spotify Web API service with OAuth2 token refresh and zero-cost local mock mode."""

from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.core.interfaces import ToolSpec

SPOTIFY_API_BASE = "https://api.spotify.com/v1"
SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_SCOPES = (
    "user-read-playback-state",
    "user-read-recently-played",
    "user-modify-playback-state",
    "playlist-read-private",
    "playlist-modify-private",
    "user-top-read",
)
VALID_SEARCH_TYPES = {"track", "artist", "album", "playlist"}
VALID_TIME_RANGES = {"short_term", "medium_term", "long_term"}
VALID_TIMESERIES_GRANULARITIES = {"day", "hour"}


def _parse_iso_utc(raw_iso: str) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime, or None if invalid."""
    clean = (raw_iso or "").strip().replace(" ", "T")
    if not clean:
        return None
    if clean.endswith("Z"):
        clean = clean[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(clean)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def build_listening_timeseries(
    tracks: list[dict[str, Any]],
    *,
    granularity: str = "day",
) -> dict[str, Any]:
    """Aggregate Spotify playback history into a chronological listening-minutes time series.

    Args:
        tracks: List of track dicts containing at least ``played_at`` (ISO-8601) and ``duration_ms``.
        granularity: Aggregation bucket size, either ``"day"`` (``YYYY-MM-DD``) or
            ``"hour"`` (``YYYY-MM-DDTHH:00:00Z``).

    Returns:
        Dictionary with ``total_minutes``, ``total_tracks``, ``granularity``, ``timeline`` and
        ``dataset_records`` (tabular records directly compatible with Natalia's DataAnalysisService).
    """
    gran = (granularity or "day").strip().lower()
    if gran not in VALID_TIMESERIES_GRANULARITIES:
        raise ValueError(
            f"Granularidad inválida '{granularity}'. Usa 'day' o 'hour'."
        )

    buckets: dict[str, dict[str, int]] = {}
    total_ms = 0
    total_tracks = 0

    for item in tracks or []:
        if not isinstance(item, dict):
            continue
        dt = _parse_iso_utc(str(item.get("played_at") or ""))
        if dt is None:
            continue
        raw_ms = item.get("duration_ms")
        try:
            duration_ms = max(0, int(raw_ms or 0))
        except (TypeError, ValueError):
            duration_ms = 0

        bucket_key = (
            dt.strftime("%Y-%m-%d")
            if gran == "day"
            else dt.strftime("%Y-%m-%dT%H:00:00Z")
        )
        entry = buckets.setdefault(bucket_key, {"duration_ms": 0, "track_count": 0})
        entry["duration_ms"] += duration_ms
        entry["track_count"] += 1
        total_ms += duration_ms
        total_tracks += 1

    timeline = [
        {
            "timestamp": key,
            "minutes": round(data["duration_ms"] / 60_000, 2),
            "track_count": data["track_count"],
        }
        for key, data in sorted(buckets.items(), key=lambda kv: kv[0])
    ]

    return {
        "status": "ok",
        "granularity": gran,
        "total_minutes": round(total_ms / 60_000, 2),
        "total_tracks": total_tracks,
        "timeline": timeline,
        "dataset_records": timeline,
    }


class SpotifyService:
    """Client for Spotify Web API (OAuth2 authorization_code) with full local mock mode."""

    def __init__(
        self,
        *,
        use_mock: bool = True,
        client_id: str = "",
        client_secret: str = "",
        redirect_uri: str = "http://localhost:8000/callback/spotify",
        token_path: Path | str = Path("data/spotify_token.json"),
        timeout_sec: float = 15.0,
    ) -> None:
        self.use_mock = bool(use_mock)
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.redirect_uri = (redirect_uri or "http://localhost:8000/callback/spotify").strip()
        self.token_path = Path(token_path)
        self.timeout_sec = float(timeout_sec)

        self._mock_tracks: list[dict[str, Any]] = [
            {
                "id": "trk_001",
                "uri": "spotify:track:trk_001",
                "name": "Midnight City",
                "artists": ["M83"],
                "album": "Hurry Up, We're Dreaming",
                "duration_ms": 243960,
                "popularity": 84,
            },
            {
                "id": "trk_002",
                "uri": "spotify:track:trk_002",
                "name": "Instant Crush",
                "artists": ["Daft Punk", "Julian Casablancas"],
                "album": "Random Access Memories",
                "duration_ms": 337560,
                "popularity": 82,
            },
            {
                "id": "trk_003",
                "uri": "spotify:track:trk_003",
                "name": "La Vereda de la Puerta de Atrás",
                "artists": ["Extremoduro"],
                "album": "Yo, Minoría Absoluta",
                "duration_ms": 244000,
                "popularity": 76,
            },
            {
                "id": "trk_004",
                "uri": "spotify:track:trk_004",
                "name": "Breathe",
                "artists": ["Fred again.."],
                "album": "Actual Life 3",
                "duration_ms": 209000,
                "popularity": 80,
            },
            {
                "id": "trk_005",
                "uri": "spotify:track:trk_005",
                "name": "The Less I Know The Better",
                "artists": ["Tame Impala"],
                "album": "Currents",
                "duration_ms": 216320,
                "popularity": 88,
            },
        ]
        self._mock_playlists: list[dict[str, Any]] = [
            {
                "id": "pl_focus_01",
                "name": "Deep Focus Código",
                "description": "Electrónica ambiental y synthwave para programar sin distracciones.",
                "public": False,
                "tracks": ["spotify:track:trk_001", "spotify:track:trk_002"],
            },
            {
                "id": "pl_run_02",
                "name": "Running 170 BPM",
                "description": "Ritmo constante para tiradas largas.",
                "public": False,
                "tracks": ["spotify:track:trk_004", "spotify:track:trk_005"],
            },
        ]
        self._mock_playback: dict[str, Any] = {
            "is_playing": True,
            "device": "MacBook Pro · Spotify",
            "progress_ms": 92400,
            "track": self._mock_tracks[0],
        }

    # ------------------------------------------------------------------
    # OAuth2 helpers
    # ------------------------------------------------------------------
    def get_authorization_url(self, state: str = "") -> str:
        """Build the Spotify OAuth2 authorization URL for user consent."""
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "scope": " ".join(SPOTIFY_SCOPES),
        }
        if state:
            params["state"] = state
        return f"{SPOTIFY_AUTH_URL}?{urllib.parse.urlencode(params)}"

    def _basic_auth_header(self) -> str:
        raw = f"{self.client_id}:{self.client_secret}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")

    def _load_token(self) -> dict[str, Any]:
        if not self.token_path.exists():
            raise RuntimeError(
                f"No existe el token de Spotify en {self.token_path}. "
                "Completa primero el flujo OAuth2 o activa USE_MOCK_SPOTIFY=true."
            )
        return json.loads(self.token_path.read_text(encoding="utf-8"))

    def _save_token(self, token_data: dict[str, Any]) -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(json.dumps(token_data, ensure_ascii=False, indent=2), encoding="utf-8")

    def exchange_code(self, code: str) -> dict[str, Any]:
        """Exchange an OAuth2 authorization code for access + refresh tokens and persist them."""
        body = urllib.parse.urlencode(
            {
                "grant_type": "authorization_code",
                "code": code.strip(),
                "redirect_uri": self.redirect_uri,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            SPOTIFY_TOKEN_URL,
            data=body,
            method="POST",
            headers={
                "Authorization": self._basic_auth_header(),
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        data["expires_at"] = int(time.time()) + int(data.get("expires_in", 3600))
        self._save_token(data)
        return data

    def _refresh_access_token(self, token_data: dict[str, Any]) -> dict[str, Any]:
        refresh_token = str(token_data.get("refresh_token") or "").strip()
        if not refresh_token:
            raise RuntimeError("El token de Spotify no contiene refresh_token para renovar la sesión.")
        body = urllib.parse.urlencode(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            SPOTIFY_TOKEN_URL,
            data=body,
            method="POST",
            headers={
                "Authorization": self._basic_auth_header(),
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            refreshed = json.loads(resp.read().decode("utf-8"))
        updated = {
            **token_data,
            **refreshed,
            "refresh_token": refreshed.get("refresh_token") or refresh_token,
            "expires_at": int(time.time()) + int(refreshed.get("expires_in", 3600)),
        }
        self._save_token(updated)
        return updated

    def _get_valid_access_token(self) -> str:
        token_data = self._load_token()
        expires_at = int(token_data.get("expires_at") or 0)
        if not token_data.get("access_token") or expires_at <= int(time.time()) + 30:
            token_data = self._refresh_access_token(token_data)
        return str(token_data["access_token"])

    def _api_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        access_token = self._get_valid_access_token()
        url = f"{SPOTIFY_API_BASE}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        data_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }
        if data_bytes is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data_bytes, method=method.upper(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"Error Spotify API ({exc.code}): {detail}") from exc

    # ------------------------------------------------------------------
    # Public domain methods
    # ------------------------------------------------------------------
    def search_spotify(
        self,
        query: str,
        search_type: str = "track",
        limit: int = 5,
    ) -> dict[str, Any]:
        """Search tracks, artists, albums, or playlists in Spotify."""
        clean_q = (query or "").strip()
        if not clean_q:
            return {"status": "error", "message": "La consulta de búsqueda no puede estar vacía."}
        stype = (search_type or "track").strip().lower()
        if stype not in VALID_SEARCH_TYPES:
            stype = "track"
        safe_limit = max(1, min(int(limit or 5), 20))

        if self.use_mock:
            q_low = clean_q.lower()
            if stype == "playlist":
                matches = [
                    {
                        "id": pl["id"],
                        "name": pl["name"],
                        "description": pl["description"],
                        "tracks_total": len(pl["tracks"]),
                    }
                    for pl in self._mock_playlists
                    if q_low in pl["name"].lower() or q_low in pl["description"].lower()
                ]
            else:
                matches = [
                    t
                    for t in self._mock_tracks
                    if q_low in t["name"].lower()
                    or q_low in t["album"].lower()
                    or any(q_low in a.lower() for a in t["artists"])
                ]
                if not matches:
                    matches = list(self._mock_tracks[:safe_limit])
            return {
                "status": "ok",
                "source": "mock",
                "query": clean_q,
                "search_type": stype,
                "results": matches[:safe_limit],
            }

        raw = self._api_request(
            "GET",
            "/search",
            params={"q": clean_q, "type": stype, "limit": safe_limit},
        )
        bucket = raw.get(f"{stype}s", {}) if isinstance(raw, dict) else {}
        items = bucket.get("items", []) if isinstance(bucket, dict) else []
        simplified: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            if stype == "track":
                simplified.append(
                    {
                        "id": item.get("id", ""),
                        "uri": item.get("uri", ""),
                        "name": item.get("name", ""),
                        "artists": [a.get("name", "") for a in item.get("artists", []) if isinstance(a, dict)],
                        "album": (item.get("album") or {}).get("name", ""),
                        "duration_ms": item.get("duration_ms", 0),
                    }
                )
            else:
                simplified.append(
                    {
                        "id": item.get("id", ""),
                        "uri": item.get("uri", ""),
                        "name": item.get("name", ""),
                    }
                )
        return {
            "status": "ok",
            "source": "spotify",
            "query": clean_q,
            "search_type": stype,
            "results": simplified,
        }

    def get_current_playback(self) -> dict[str, Any]:
        """Get current playback state and active track."""
        if self.use_mock:
            return {
                "status": "ok",
                "source": "mock",
                "is_playing": self._mock_playback["is_playing"],
                "device": self._mock_playback["device"],
                "progress_ms": self._mock_playback["progress_ms"],
                "track": self._mock_playback["track"],
            }

        raw = self._api_request("GET", "/me/player")
        if not raw:
            return {"status": "ok", "source": "spotify", "is_playing": False, "track": None}
        item = raw.get("item") or {}
        return {
            "status": "ok",
            "source": "spotify",
            "is_playing": bool(raw.get("is_playing")),
            "device": (raw.get("device") or {}).get("name", ""),
            "progress_ms": int(raw.get("progress_ms") or 0),
            "track": {
                "id": item.get("id", ""),
                "uri": item.get("uri", ""),
                "name": item.get("name", ""),
                "artists": [a.get("name", "") for a in item.get("artists", []) if isinstance(a, dict)],
                "album": (item.get("album") or {}).get("name", ""),
            }
            if item
            else None,
        }

    def list_playlists(self, limit: int = 10) -> dict[str, Any]:
        """List the user's Spotify playlists."""
        safe_limit = max(1, min(int(limit or 10), 50))
        if self.use_mock:
            items = [
                {
                    "id": pl["id"],
                    "name": pl["name"],
                    "description": pl["description"],
                    "public": pl["public"],
                    "tracks_total": len(pl["tracks"]),
                }
                for pl in self._mock_playlists[:safe_limit]
            ]
            return {"status": "ok", "source": "mock", "count": len(items), "playlists": items}

        raw = self._api_request("GET", "/me/playlists", params={"limit": safe_limit})
        items = [
            {
                "id": pl.get("id", ""),
                "name": pl.get("name", ""),
                "description": pl.get("description", ""),
                "public": bool(pl.get("public")),
                "tracks_total": int((pl.get("tracks") or {}).get("total") or 0),
            }
            for pl in raw.get("items", [])
            if isinstance(pl, dict)
        ]
        return {"status": "ok", "source": "spotify", "count": len(items), "playlists": items}

    def create_playlist(
        self,
        name: str,
        description: str = "",
        public: bool = False,
    ) -> dict[str, Any]:
        """Create a new Spotify playlist."""
        clean_name = (name or "").strip()
        if not clean_name:
            return {"status": "error", "message": "El nombre de la playlist es obligatorio."}

        if self.use_mock:
            new_id = f"pl_mock_{len(self._mock_playlists) + 1:02d}"
            playlist = {
                "id": new_id,
                "name": clean_name,
                "description": (description or "").strip(),
                "public": bool(public),
                "tracks": [],
            }
            self._mock_playlists.append(playlist)
            return {
                "status": "created",
                "source": "mock",
                "playlist": {
                    "id": playlist["id"],
                    "name": playlist["name"],
                    "description": playlist["description"],
                    "public": playlist["public"],
                    "tracks_total": 0,
                },
            }

        me = self._api_request("GET", "/me")
        user_id = str(me.get("id") or "").strip()
        if not user_id:
            return {"status": "error", "message": "No se pudo obtener el ID de usuario en Spotify."}
        created = self._api_request(
            "POST",
            f"/users/{urllib.parse.quote(user_id)}/playlists",
            payload={
                "name": clean_name,
                "description": (description or "").strip(),
                "public": bool(public),
            },
        )
        return {
            "status": "created",
            "source": "spotify",
            "playlist": {
                "id": created.get("id", ""),
                "name": created.get("name", clean_name),
                "description": created.get("description", ""),
                "public": bool(created.get("public")),
                "url": (created.get("external_urls") or {}).get("spotify", ""),
            },
        }

    def add_tracks_to_playlist(
        self,
        playlist_id: str,
        track_uris: list[str],
    ) -> dict[str, Any]:
        """Add one or more Spotify track URIs to an existing playlist."""
        clean_pid = (playlist_id or "").strip()
        uris = [str(u).strip() for u in (track_uris or []) if str(u).strip()]
        if not clean_pid:
            return {"status": "error", "message": "Debes indicar el playlist_id."}
        if not uris:
            return {"status": "error", "message": "Debes indicar al menos un URI de canción."}

        if self.use_mock:
            for pl in self._mock_playlists:
                if pl["id"] == clean_pid:
                    pl["tracks"].extend(uris)
                    return {
                        "status": "updated",
                        "source": "mock",
                        "playlist_id": clean_pid,
                        "added_count": len(uris),
                        "tracks_total": len(pl["tracks"]),
                    }
            return {"status": "error", "message": f"No se encontró la playlist '{clean_pid}'."}

        resp = self._api_request(
            "POST",
            f"/playlists/{urllib.parse.quote(clean_pid)}/tracks",
            payload={"uris": uris},
        )
        return {
            "status": "updated",
            "source": "spotify",
            "playlist_id": clean_pid,
            "added_count": len(uris),
            "snapshot_id": resp.get("snapshot_id", ""),
        }

    def get_top_tracks(
        self,
        time_range: str = "short_term",
        limit: int = 5,
    ) -> dict[str, Any]:
        """Retrieve the user's top tracks for a given period."""
        tr = (time_range or "short_term").strip().lower()
        if tr not in VALID_TIME_RANGES:
            tr = "short_term"
        safe_limit = max(1, min(int(limit or 5), 20))

        if self.use_mock:
            ranked = sorted(self._mock_tracks, key=lambda t: t.get("popularity", 0), reverse=True)
            return {
                "status": "ok",
                "source": "mock",
                "time_range": tr,
                "tracks": ranked[:safe_limit],
            }

        raw = self._api_request(
            "GET",
            "/me/top/tracks",
            params={"time_range": tr, "limit": safe_limit},
        )
        tracks = [
            {
                "id": item.get("id", ""),
                "uri": item.get("uri", ""),
                "name": item.get("name", ""),
                "artists": [a.get("name", "") for a in item.get("artists", []) if isinstance(a, dict)],
                "album": (item.get("album") or {}).get("name", ""),
            }
            for item in raw.get("items", [])
            if isinstance(item, dict)
        ]
        return {"status": "ok", "source": "spotify", "time_range": tr, "tracks": tracks}

    def get_recently_played(
        self,
        *,
        limit: int = 20,
        after_iso: str = "",
        before_iso: str = "",
    ) -> dict[str, Any]:
        """Return recently played Spotify tracks and playlist/context URIs within an optional time window."""
        safe_limit = max(1, min(50, int(limit or 20)))

        def _iso_to_ms(raw_iso: str) -> int | None:
            clean = (raw_iso or "").strip().replace(" ", "T")
            if not clean:
                return None
            if clean.endswith("Z"):
                clean = clean[:-1] + "+00:00"
            dt = datetime.fromisoformat(clean)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp() * 1000)

        after_ms = _iso_to_ms(after_iso)
        before_ms = _iso_to_ms(before_iso)

        if self.use_mock:
            items = [
                {
                    "played_at": after_iso or "2026-12-10T08:25:00Z",
                    "track_name": "Midnight City",
                    "artists": ["M83"],
                    "uri": "spotify:track:trk_001",
                    "duration_ms": 243960,
                    "context_type": "playlist",
                    "context_uri": "spotify:playlist:pl_hyrox_demo",
                    "context_name": "Hyrox Fuego 🔥",
                },
                {
                    "played_at": after_iso or "2026-12-10T08:30:00Z",
                    "track_name": "Instant Crush",
                    "artists": ["Daft Punk", "Julian Casablancas"],
                    "uri": "spotify:track:trk_002",
                    "duration_ms": 337560,
                    "context_type": "playlist",
                    "context_uri": "spotify:playlist:pl_hyrox_demo",
                    "context_name": "Hyrox Fuego 🔥",
                },
            ][:safe_limit]
            return {
                "status": "ok",
                "source": "mock",
                "count": len(items),
                "playlists": ["Hyrox Fuego 🔥"],
                "tracks": items,
            }

        params: dict[str, Any] = {"limit": safe_limit}
        # Spotify API only permits one of `after` or `before` per request; pass `after` and filter `before` locally
        if after_ms is not None:
            params["after"] = after_ms - 180_000
        elif before_ms is not None:
            params["before"] = before_ms

        try:
            raw = self._api_request("GET", "/me/player/recently-played", params=params)
        except RuntimeError as exc:
            msg = str(exc)
            if "403" in msg or "401" in msg or "insufficient" in msg.lower():
                return {
                    "status": "scope_upgrade_required",
                    "source": "spotify",
                    "message": (
                        "Falta re-autorizar Spotify para activar el permiso `user-read-recently-played` "
                        "(abre Configuración o /api/integrations/oauth)."
                    ),
                    "playlists": [],
                    "tracks": [],
                }
            raise

        playlist_names: dict[str, str] = {}
        try:
            pl_res = self.list_playlists(limit=25)
            for pl in pl_res.get("playlists") or []:
                if pl.get("uri") and pl.get("name"):
                    playlist_names[str(pl["uri"])] = str(pl["name"])
        except Exception:
            pass

        tracks_out: list[dict[str, Any]] = []
        seen_playlists: list[str] = []
        for entry in raw.get("items") or []:
            if not isinstance(entry, dict):
                continue
            played_at = str(entry.get("played_at") or "")
            played_ms = _iso_to_ms(played_at)
            if before_ms is not None and played_ms is not None and played_ms > before_ms + 300_000:
                continue
            if after_ms is not None and played_ms is not None and played_ms < after_ms - 300_000:
                continue

            tr = entry.get("track") or {}
            ctx = entry.get("context") if isinstance(entry.get("context"), dict) else {}
            ctx_uri = str(ctx.get("uri") or "")
            ctx_type = str(ctx.get("type") or "")
            ctx_name = playlist_names.get(ctx_uri, "")
            if not ctx_name and ctx_type == "playlist" and ":" in ctx_uri:
                pid = ctx_uri.split(":")[-1]
                try:
                    pl_meta = self._api_request("GET", f"/playlists/{pid}", params={"fields": "name"})
                    ctx_name = str(pl_meta.get("name") or "")
                    if ctx_name:
                        playlist_names[ctx_uri] = ctx_name
                except Exception:
                    ctx_name = ""

            if ctx_name and ctx_name not in seen_playlists:
                seen_playlists.append(ctx_name)

            tracks_out.append(
                {
                    "played_at": played_at,
                    "track_name": str(tr.get("name") or ""),
                    "artists": [a.get("name", "") for a in tr.get("artists", []) if isinstance(a, dict)],
                    "uri": str(tr.get("uri") or ""),
                    "duration_ms": int(tr.get("duration_ms") or 0),
                    "context_type": ctx_type,
                    "context_uri": ctx_uri,
                    "context_name": ctx_name,
                }
            )

        return {
            "status": "ok",
            "source": "spotify",
            "count": len(tracks_out),
            "playlists": seen_playlists,
            "tracks": tracks_out,
        }

    def get_listening_timeseries(
        self,
        *,
        limit: int = 50,
        granularity: str = "day",
        after_iso: str = "",
        before_iso: str = "",
    ) -> dict[str, Any]:
        """Fetch recently played tracks and aggregate listening minutes into a time series."""
        recent = self.get_recently_played(
            limit=limit,
            after_iso=after_iso,
            before_iso=before_iso,
        )
        if recent.get("status") != "ok":
            return recent

        ts = build_listening_timeseries(
            recent.get("tracks") or [],
            granularity=granularity,
        )
        ts["source"] = recent.get("source", "spotify")
        return ts

    def build_tools(self) -> list[ToolSpec]:
        """Return ToolSpec definitions exposed to Sofía (music specialist)."""
        return [
            ToolSpec(
                name="search_spotify",
                description="Busca canciones, artistas, álbumes o playlists en Spotify.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Texto a buscar (canción, artista, género o álbum)."},
                        "search_type": {
                            "type": "string",
                            "description": "Tipo de búsqueda: track, artist, album o playlist (por defecto track).",
                        },
                        "limit": {"type": "integer", "description": "Máximo de resultados (1-20, por defecto 5)."},
                    },
                    "required": ["query"],
                },
                func=self.search_spotify,
            ),
            ToolSpec(
                name="get_current_playback",
                description="Consulta qué canción se está reproduciendo ahora mismo en Spotify y en qué dispositivo.",
                parameters={"type": "object", "properties": {}},
                func=self.get_current_playback,
            ),
            ToolSpec(
                name="list_playlists",
                description="Lista las playlists del usuario en Spotify.",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Número máximo de playlists (por defecto 10)."}
                    },
                },
                func=self.list_playlists,
            ),
            ToolSpec(
                name="create_playlist",
                description="Crea una nueva playlist en la cuenta de Spotify del usuario.",
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Nombre de la nueva playlist."},
                        "description": {"type": "string", "description": "Descripción opcional de la playlist."},
                        "public": {"type": "boolean", "description": "Si true será pública; por defecto false (privada)."},
                    },
                    "required": ["name"],
                },
                func=self.create_playlist,
            ),
            ToolSpec(
                name="add_tracks_to_playlist",
                description="Añade canciones (por URI de Spotify, ej. spotify:track:...) a una playlist existente.",
                parameters={
                    "type": "object",
                    "properties": {
                        "playlist_id": {"type": "string", "description": "ID de la playlist destino."},
                        "track_uris": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Lista de URIs de canciones de Spotify a añadir.",
                        },
                    },
                    "required": ["playlist_id", "track_uris"],
                },
                func=self.add_tracks_to_playlist,
            ),
            ToolSpec(
                name="get_top_tracks",
                description="Obtiene las canciones más escuchadas del usuario en Spotify (short_term, medium_term o long_term).",
                parameters={
                    "type": "object",
                    "properties": {
                        "time_range": {
                            "type": "string",
                            "description": "Ventana temporal: short_term (4 semanas), medium_term (6 meses) o long_term.",
                        },
                        "limit": {"type": "integer", "description": "Número máximo de canciones (por defecto 5)."},
                    },
                },
                func=self.get_top_tracks,
            ),
            ToolSpec(
                name="get_recently_played",
                description="Consulta las últimas canciones reproducidas en Spotify y qué playlist sonaba (opcionalmente filtradas por ventana ISO).",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Máximo de canciones recientes (1-50, defecto 20)."},
                        "after_iso": {"type": "string", "description": "Inicio opcional ISO para filtrar reproducción (ej. inicio entreno)."},
                        "before_iso": {"type": "string", "description": "Fin opcional ISO para filtrar reproducción (ej. fin entreno)."},
                    },
                },
                func=self.get_recently_played,
            ),
            ToolSpec(
                name="get_listening_timeseries",
                description="Calcula minutos totales de escucha y genera una serie temporal (por día u hora) a partir del historial reciente de Spotify.",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Máximo de canciones recientes a analizar (1-50, defecto 50)."},
                        "granularity": {"type": "string", "description": "Agrupación temporal: 'day' (día) o 'hour' (hora)."},
                        "after_iso": {"type": "string", "description": "Inicio opcional ISO para filtrar reproducción."},
                        "before_iso": {"type": "string", "description": "Fin opcional ISO para filtrar reproducción."},
                    },
                },
                func=self.get_listening_timeseries,
            ),
        ]
