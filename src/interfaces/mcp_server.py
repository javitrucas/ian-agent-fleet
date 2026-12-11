"""MCP server: use the fleet from Claude Code, Claude Desktop or any MCP client.

Served over Streamable HTTP at ``/mcp`` on the same FastAPI app as the web UI, behind the
same protection (host check + ``WEB_AUTH_TOKEN`` as a Bearer token). Example:

    claude mcp add --transport http ian http://localhost:8000/mcp \
        --header "Authorization: Bearer $(cat data/web_auth_token)"

Deliberately missing: approving pending actions. An MCP client is driven by a model, and
in this fleet only the user approves destructive or outward actions (Telegram, web UI).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from src.core.agent_catalog import FLEET

if TYPE_CHECKING:
    from src.factory import AppContainer

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"

_INSTRUCTIONS = (
    "Flota personal de agentes de Javi, coordinada por Ian. Usa `ask_ian` para cualquier petición en lenguaje "
    "natural (agenda, correo, notas de Obsidian, finanzas, entrenos, música, idiomas, navegación web, código del "
    "repo): Ian decide qué especialista la resuelve. Las acciones destructivas o hacia fuera quedan pendientes "
    "de que el usuario las apruebe en Telegram (/pendientes) o en la web; desde aquí no se pueden aprobar."
)


def build_fleet_mcp(container: "AppContainer") -> FastMCP:
    mcp = FastMCP(
        name="ian-agent-fleet",
        instructions=_INSTRUCTIONS,
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        # Host/DNS-rebinding checks and auth are done by install_web_security for the whole app.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    orchestrator = container.orchestrator

    @mcp.tool()
    async def ask_ian(message: str, conversation_id: str = "default") -> dict[str, Any]:
        """Send a request to Ian, the orchestrator, and get the fleet's answer.

        Use the same conversation_id to keep context across calls.
        """
        session_id = f"mcp:{conversation_id.strip() or 'default'}"
        result = await asyncio.to_thread(orchestrator.handle_user_message, session_id, message)
        return {
            "reply": result.reply,
            "agents_used": result.agents_used,
            "tools_used": [t.tool_name for t in result.tools_executed],
            "pending_approvals": [
                {"id": c.confirmation_id, "summary": c.summary_text} for c in result.pending_confirmations
            ],
            "note": "Las aprobaciones pendientes las confirma el usuario en Telegram (/pendientes) o en la web."
            if result.pending_confirmations
            else "",
        }

    @mcp.tool()
    async def list_agents() -> list[dict[str, Any]]:
        """List the fleet's agents with their role and skills."""
        active = set(orchestrator.specialists) | {"orchestrator"}
        return [
            {
                "id": spec.profile.id,
                "name": spec.profile.name,
                "profession": spec.profile.profession,
                "skills": list(spec.profile.skills),
            }
            for spec in FLEET
            if spec.profile.id in active
        ]

    @mcp.tool()
    async def search_memory(query: str, top_k: int = 6) -> dict[str, Any]:
        """Search what the fleet remembers about the user (preferences and personal facts)."""
        return await asyncio.to_thread(container.memory_store.search_memories, query, top_k)

    @mcp.tool()
    async def recall_recent_days(days: int = 7, query: str = "") -> dict[str, Any]:
        """What happened on recent days (from the nightly summaries), optionally filtered by topic."""
        return await asyncio.to_thread(container.memory_store.recall_recent_days, days, query)

    @mcp.tool()
    async def list_pending_approvals() -> list[dict[str, Any]]:
        """Actions waiting for the user's approval (read-only: approve them in Telegram or the web)."""

        def _load() -> list[dict[str, Any]]:
            container.db.expire_stale_confirmations(getattr(container.settings, "confirmation_ttl_hours", 24))
            return container.db.list_pending_confirmations(limit=20)

        rows = await asyncio.to_thread(_load)
        return [{"id": r["id"], "summary": r["summary_text"], "created_at": r["created_at"]} for r in rows]

    @mcp.tool()
    async def get_spend_today() -> dict[str, Any]:
        """Estimated model spend today per agent and the daily budget."""
        guard = getattr(container, "budget_guard", None)
        if guard is None:
            return {"status": "unavailable"}
        return await asyncio.to_thread(guard.spend_today, use_cache=False)

    return mcp


def install_mcp(app: FastAPI, container: "AppContainer") -> FastMCP:
    """Mount the MCP endpoint at ``/mcp`` and run its session manager with the app."""
    mcp = build_fleet_mcp(container)
    mcp_app = mcp.streamable_http_app()
    # Prepend so the SPA catch-all route never shadows it.
    for route in reversed(mcp_app.routes):
        app.router.routes.insert(0, route)

    stack = contextlib.AsyncExitStack()

    @app.on_event("startup")
    async def _start_mcp() -> None:
        await stack.enter_async_context(mcp.session_manager.run())
        logger.info("Servidor MCP activo en %s", MCP_PATH)

    @app.on_event("shutdown")
    async def _stop_mcp() -> None:
        await stack.aclose()

    return mcp
