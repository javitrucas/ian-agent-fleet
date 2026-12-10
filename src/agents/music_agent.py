"""Music specialist agent (Sofía - Músico) connected to Spotify Web API (or mock mode)."""

from __future__ import annotations

from src.agents.base import SpecialistAgent, current_datetime_context
from src.config import Settings
from src.core.database import Database
from src.core.interfaces import LLMClient
from src.core.memory import PreferenceMemoryStore
from src.tools.spotify_api import SpotifyService


def build_music_agent(
    *,
    spotify_service: SpotifyService,
    llm_client: LLMClient,
    db: Database,
    settings: Settings,
    memory_store: PreferenceMemoryStore | None = None,
) -> SpecialistAgent:
    """Instantiate Sofía - Músico, the Spotify music specialist agent."""

    def _prompt() -> str:
        prefs_block = memory_store.get_prompt_block("music") if memory_store else ""
        return (
            "Eres **Sofía**, la Agente Músico de la flota, especialista en Spotify, playlists y recomendaciones musicales.\n"
            f"{current_datetime_context(settings.timezone)}\n\n"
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
            "4. Responde en español natural, cercano y con buen criterio musical."
            f"{prefs_block}"
        )

    return SpecialistAgent(
        name="music",
        description="Busca música en Spotify, consulta reproducción actual y top tracks, y crea o gestiona playlists.",
        system_prompt_builder=_prompt,
        model_name=settings.specialist_model,
        tools=spotify_service.build_tools(),
        llm_client=llm_client,
        db=db,
        settings=settings,
    )
