"""Dependencies for the MCP tools (fastmcp ``Depends``, D-64). Each tool call gets one
database session (committed when the tool returns, rolled back if it raises), a guard and
the tools over that session. ``Services`` comes from the app's lifespan state."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any

from fastmcp import Context
from fastmcp.dependencies import CurrentRequest, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from foo_coworkers import db
from foo_coworkers.knowledge import Knowledge
from foo_coworkers.mcp.audit import AuditStore
from foo_coworkers.mcp.guard import Guard
from foo_coworkers.services import Services


def services(request: Request = CurrentRequest()) -> Services:
    found: Services = request.state.services
    return found


def session(services: Services = Depends(services)) -> AbstractAsyncContextManager[AsyncSession]:
    return db.session_scope(services.sessions)


def knowledge(services: Services = Depends(services), session: AsyncSession = Depends(session)) -> Knowledge:
    return services.knowledge.knowledge(session)


def guard(services: Services = Depends(services), knowledge: Knowledge = Depends(knowledge)) -> Guard:
    return Guard(
        secret=services.settings.mcp_shared_secret,
        registry=services.registry(),
        access=knowledge.access,
        denylist=services.settings.denylist,
        directory=services.directory,
        audit=AuditStore(services.sessions),
        security=services.security_checks(),
    )


def tool_meta(ctx: Context) -> Mapping[str, Any] | None:
    """The tool call's ``_meta``, where the patched plugin puts the conversation (D-27)."""
    request = ctx.request_context
    return request.meta if request is not None else None
