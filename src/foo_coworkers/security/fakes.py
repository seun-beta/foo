"""In-memory stand-ins for the security checks, for tests of the guard and the MCP servers."""

from __future__ import annotations

from foo_coworkers.contracts import CallContext, Evidence, SearchHit
from foo_coworkers.mcp.guard import SecurityChecks


class NoLimits:
    async def refusal(self, ctx: CallContext) -> str | None:
        return None


class PassScreen:
    async def hits(self, hits: list[SearchHit]) -> list[SearchHit]:
        return hits

    async def evidence(self, items: tuple[Evidence, ...]) -> tuple[Evidence, ...]:
        return items


def passing_checks() -> SecurityChecks:
    return SecurityChecks(limiter=NoLimits(), screen=PassScreen())
