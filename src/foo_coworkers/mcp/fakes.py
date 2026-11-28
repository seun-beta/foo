"""In-memory stand-ins for the knowledge layer and the coworker registry, for the MCP
server tests.

The fake access model: each user holds a set of principals (``public`` always); a DM's
readers are the requester, a private channel's are its listed members, and a public
channel's are every user the fake knows (the whole team).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from foo_coworkers.contracts import (
    PUBLIC,
    AuditEntry,
    CallContext,
    Conflict,
    CoworkerConfig,
    OwnerClaim,
    Principal,
    Scope,
    SearchHit,
    Visibility,
)
from foo_coworkers.mcp.audit import WriteClaim


@dataclass
class FakeAccess:
    principals: dict[str, frozenset[Principal]]  # username -> principals
    channel_members: dict[str, set[str]] = field(default_factory=dict)  # channel_id -> usernames

    async def readers(self, ctx: CallContext) -> set[str]:
        if ctx.channel_type == "D":
            return {ctx.username}
        if ctx.channel_type in ("P", "G"):
            return self.channel_members[ctx.channel_id]
        return set(self.principals)

    def can_read(self, username: str, visibility: Visibility) -> bool:
        return PUBLIC in visibility or bool(self.principals.get(username, frozenset()) & visibility)

    async def all_can_read(self, readers: set[str], visibility: Visibility) -> bool:
        return all(self.can_read(reader, visibility) for reader in readers)


@dataclass
class FakeIndex:
    """Word-match search over a fixed list, filtered by scope and the requester's access."""

    access: FakeAccess
    docs: list[SearchHit]
    conflict_list: list[Conflict] = field(default_factory=list)

    def _allowed(self, hit: SearchHit, ctx: CallContext, scope: Scope) -> bool:
        readable = ctx.is_scheduled or self.access.can_read(ctx.username, hit.visibility)
        return readable and scope.allows(hit.source, hit.container)

    async def search(self, query: str, *, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        words = query.lower().split()
        found = [
            doc
            for doc in self.docs
            if self._allowed(doc, ctx, scope)
            and any(word in (doc.title + " " + doc.snippet).lower() for word in words)
        ]
        return found[:limit]

    async def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        found = []
        for conflict in self.conflict_list:
            hits = tuple(hit for hit in conflict.hits if self._allowed(hit, ctx, scope))
            if topic.lower() in conflict.topic.lower() and hits:
                found.append(Conflict(conflict.topic, hits, conflict.summary))
        return found

    async def stale(self, *, ctx: CallContext, scope: Scope) -> list[SearchHit]:
        found = [doc for doc in self.docs if doc.stale and self._allowed(doc, ctx, scope)]
        return sorted(found, key=lambda doc: doc.updated_at)

    async def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        for doc in self.docs:
            if doc.doc_id == doc_id and self._allowed(doc, ctx, scope):
                return doc
        raise KeyError(doc_id)


@dataclass
class FakeGraph:
    claims: dict[str, list[OwnerClaim]]  # entity -> claims, best first

    async def who_owns(self, entity: str, *, ctx: CallContext) -> list[OwnerClaim]:
        return self.claims.get(entity, [])


@dataclass
class StaticRegistry:
    coworkers: dict[str, CoworkerConfig]  # bot_user_id -> config

    async def by_bot_user_id(self, bot_user_id: str) -> CoworkerConfig:
        return self.coworkers[bot_user_id]


@dataclass
class MemoryAudit:
    entries: list[AuditEntry] = field(default_factory=list)
    writes: dict[str, str | None] = field(default_factory=dict)

    async def record(self, entry: AuditEntry) -> None:
        self.entries.append(entry)

    async def claim_write(self, key: str, tool: str, user_id: str) -> WriteClaim:
        if key not in self.writes:
            self.writes[key] = None
            return ("new", None)
        result = self.writes[key]
        return ("running", None) if result is None else ("done", result)

    async def finish_write(self, key: str, result: str) -> None:
        self.writes[key] = result

    async def release_write(self, key: str) -> None:
        if self.writes.get(key) is None:
            self.writes.pop(key, None)
