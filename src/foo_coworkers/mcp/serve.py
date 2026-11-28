"""Serve an MCP server over stateless streamable HTTP at ``/mcp``."""

from __future__ import annotations

import logging

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from foo_coworkers.settings import get_settings


def serve(server: MCPServer, port: int) -> None:
    """Stateless, so a restart doesn't break users' open sessions (the plugin doesn't
    reconnect on "session not found"). The Host header must be one Mattermost or a local
    test uses (DNS-rebinding protection)."""
    settings = get_settings()
    hosts = [f"{settings.mcp_public_host}:{port}", f"localhost:{port}", f"127.0.0.1:{port}"]
    app = server.streamable_http_app(
        stateless_http=True, transport_security=TransportSecuritySettings(allowed_hosts=hosts)
    )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(app, host=settings.mcp_bind_host, port=port, log_level="info")
