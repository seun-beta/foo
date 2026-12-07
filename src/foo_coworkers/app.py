"""The app: one FastAPI process serving our four MCP servers, the webhooks and the
/coworker form, with the two websocket listeners in its lifespan. Run one uvicorn worker: each
would start its own listeners. Background work runs in Celery (``tasks.py``).

    /knowledge/mcp   foo-knowledge (search, conflicts, documents, ownership, routing, find_coworker)
    /redmine/mcp     foo-redmine (create and update tickets)
    /gitea/mcp       foo-gitea (files, pull requests, draft PRs, comments)
    /bookstack/mcp   foo-bookstack (edit and create wiki pages)
    /hooks/{source}  Gitea, BookStack and Redmine webhooks
    /coworker/...    the /coworker slash command: the form, pause and resume
    /health
    /docs            all of the above, the MCP servers included (``openapi.py``)

The MCP servers answer plain JSON (not SSE), so the docs page can call them too.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

import fastmcp
from fastapi import FastAPI

from foo_coworkers import openapi
from foo_coworkers.coworkers import form
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.mcp import bookstack_server, gitea_server, knowledge_server, redmine_server
from foo_coworkers.observability import tracing
from foo_coworkers.security import listener
from foo_coworkers.security.citations import CheckLog, host_of
from foo_coworkers.services import Services
from foo_coworkers.settings import get_settings
from foo_coworkers.sync import mattermost, receiver
from foo_coworkers.sync.queue import enqueue_catch_up

log = logging.getLogger(__name__)

SETTINGS = get_settings()
# Continue the plugin's trace from each tool call's _meta, with no fastmcp spans.
fastmcp.settings.telemetry_mode = SETTINGS.tracing.fastmcp_mode
HOSTS = [SETTINGS.app.public_host]  # besides localhost (DNS-rebinding protection)
MCP_SERVERS = {
    "knowledge": knowledge_server.build_server(),
    "redmine": redmine_server.build_server(),
    "gitea": gitea_server.build_server(),
    "bookstack": bookstack_server.build_server(),
}
MCP_APPS = {
    name: server.http_app(path="/mcp", stateless_http=True, json_response=True, allowed_hosts=HOSTS)
    for name, server in MCP_SERVERS.items()
}


async def citation_listener(services: Services, admin: Mattermost) -> None:
    settings = services.settings
    ours = [settings.mm_url, settings.gitea_url, settings.bookstack_url, settings.redmine_url]
    trusted = frozenset(host_of(url) for url in ours) | frozenset(settings.security.citation_trusted_hosts)
    socket_url = settings.mm_api_url.replace("http", "ws", 1) + "/api/v4/websocket"
    bots = await services.registry().bot_user_ids()
    await listener.run(
        admin,
        bots,
        CheckLog(services.sessions),
        trusted,
        socket_url,
        settings.security.listener_retry_seconds,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[dict[str, Any]]:
    tracing.client()  # the Langfuse tracer provider is in place before the first tool call
    services = await Services.open(SETTINGS)
    admin = await Mattermost.login_admin(SETTINGS)
    authorization = services.knowledge.clients.mm.headers["Authorization"]
    await openapi.install(app, MCP_SERVERS)
    async with AsyncExitStack() as stack:
        for mcp_app in MCP_APPS.values():
            await stack.enter_async_context(mcp_app.lifespan(app))
        listeners = [
            asyncio.create_task(mattermost.listen(SETTINGS, authorization, enqueue_catch_up)),
            asyncio.create_task(citation_listener(services, admin)),
        ]
        try:
            yield {"services": services, "admin": admin}
        finally:
            for task in listeners:
                task.cancel()
            await asyncio.gather(*listeners, return_exceptions=True)
            await admin.aclose()
            await services.aclose()
            tracing.shutdown()


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per API call otherwise

app = FastAPI(title="Foo coworkers", lifespan=lifespan, telemetry={"tracing": SETTINGS.tracing.fastapi_spans})
app.include_router(receiver.router)
app.include_router(form.router)
for name, mcp_app in MCP_APPS.items():
    app.mount(f"/{name}", mcp_app)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
