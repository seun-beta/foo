"""In-memory stand-ins for the security checks, for tests of the guard and the MCP servers."""

from __future__ import annotations

from dataclasses import dataclass, field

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


@dataclass
class MemoryLinks:
    recorded: list[tuple[str, str, list[str]]] = field(default_factory=list)  # (tool, user_id, urls)

    async def record(
        self, *, tool: str, bot_user_id: str, user_id: str, channel_id: str, urls: list[str]
    ) -> None:
        self.recorded.append((tool, user_id, urls))


def passing_checks() -> SecurityChecks:
    """Checks that let everything through and remember the links."""
    return SecurityChecks(limiter=NoLimits(), screen=PassScreen(), links=MemoryLinks())
