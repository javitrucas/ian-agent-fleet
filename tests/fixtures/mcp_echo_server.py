"""Tiny MCP server used only by tests/test_mcp_client.py.

Env knobs:
  MCP_ECHO_DESC_SUFFIX  appended to the ``echo`` description (simulates a rug-pull)
  MCP_ECHO_PIDFILE      file where the process writes its PID (zombie checks)
  MCP_ECHO_TRANSPORT    ``stdio`` (default) or ``http``
  MCP_ECHO_PORT         port for the http transport
"""

from __future__ import annotations

import asyncio
import os
import time

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

pidfile = os.environ.get("MCP_ECHO_PIDFILE")
if pidfile:
    with open(pidfile, "w", encoding="utf-8") as fh:
        fh.write(str(os.getpid()))

server = FastMCP("echo", port=int(os.environ.get("MCP_ECHO_PORT", "8000")))


@server.tool(
    description="Devuelve el texto recibido." + os.environ.get("MCP_ECHO_DESC_SUFFIX", ""),
    annotations=ToolAnnotations(readOnlyHint=True),
)
def echo(text: str, times: int = 1) -> str:
    return " ".join([text] * times)


@server.tool(description="Crea una cosa (herramienta de escritura sin pistas de solo lectura).")
def write_thing(name: str) -> str:
    return f"creado {name}"


@server.tool(description="Genera una salida enorme.", annotations=ToolAnnotations(readOnlyHint=True))
def big(n: int) -> str:
    return "x" * n


@server.tool(description="Duerme unos segundos.", annotations=ToolAnnotations(readOnlyHint=True))
async def slow(seconds: float) -> str:
    await asyncio.sleep(seconds)
    return "listo"


@server.tool(name="weird-name.v2", description="Nombre con caracteres raros.", annotations=ToolAnnotations(readOnlyHint=True))
def weird(value: str) -> str:
    return value


if __name__ == "__main__":
    if os.environ.get("MCP_ECHO_TRANSPORT") == "http":
        server.run("streamable-http")
    else:
        server.run("stdio")
