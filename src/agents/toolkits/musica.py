"""Paquete «musica» de Ian: Spotify (búsqueda, qué suena, playlists; sin control de reproducción) — antes Sofía."""

from __future__ import annotations

from src.agents.toolkits import Toolkit
from src.core.memory import PreferenceMemoryStore
from src.tools.spotify_api import SpotifyService


def build_musica_toolkit(
    *,
    spotify_service: SpotifyService,
    memory_store: PreferenceMemoryStore | None = None,
) -> Toolkit:
    """Spotify search, playback state, top tracks and playlists."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("music") if memory_store else ""
        return (
            "HERRAMIENTAS DISPONIBLES:\n"
            "- `search_spotify`: busca canciones, artistas, álbumes o playlists.\n"
            "- `get_current_playback`: consulta qué suena ahora mismo y en qué dispositivo.\n"
            "- `list_playlists`: muestra las playlists del usuario.\n"
            "- `create_playlist` y `add_tracks_to_playlist`: crea playlists a medida y añade canciones por URI.\n"
            "- `get_top_tracks`: consulta las canciones más escuchadas (`short_term`, `medium_term`, `long_term`).\n\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Consulta siempre las herramientas reales de Spotify antes de afirmar qué está sonando o qué playlists existen.\n"
            "2. Cuando crees una playlist con canciones, busca primero los URIs con `search_spotify` antes de llamar a `add_tracks_to_playlist`.\n"
            "3. Nunca inventes URIs, canciones ni confirmaciones de creación que no haya devuelto la herramienta.\n"
            "4. NO PUEDES REPRODUCIR MÚSICA (no hay herramienta de reproducción): si piden ponerla, recomienda o crea la "
            "playlist y di que la abra él en Spotify. Nunca digas que la has puesto a sonar.\n"
            "5. Si piden CREAR una playlist, créala de verdad (`create_playlist` + `search_spotify` + `add_tracks_to_playlist`) "
            "y da su enlace; no te limites a recomendar una que ya exista.\n"
            "6. Recomienda con buen criterio musical."
            f"{prefs_block}"
        )

    return Toolkit(
        id="musica",
        label="Spotify",
        scope="music",
        summary="Spotify: buscar música, qué suena ahora, top tracks y crear o editar playlists.",
        tools=list(spotify_service.build_tools()),
        instructions=_prompt,
    )
