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

    def readers(self, ctx: CallContext) -> set[str]:
        if ctx.channel_type == "D":
            return {ctx.username}
        if ctx.channel_type in ("P", "G"):
            return self.channel_members[ctx.channel_id]
        return set(self.principals)

    def can_read(self, username: str, visibility: Visibility) -> bool:
        return PUBLIC in visibility or bool(self.principals.get(username, frozenset()) & visibility)

    def all_can_read(self, readers: set[str], visibility: Visibility) -> bool:
        return all(self.can_read(r, visibility) for r in readers)


@dataclass
class FakeIndex:
    """Word-match search over a fixed list, filtered by scope and the requester's access."""

    access: FakeAccess
    docs: list[SearchHit]
    conflict_list: list[Conflict] = field(default_factory=list)

    def _allowed(self, hit: SearchHit, ctx: CallContext, scope: Scope) -> bool:
        readable = ctx.is_scheduled or self.access.can_read(ctx.username, hit.visibility)
        return readable and scope.allows(hit.source, hit.container)

    def search(self, query: str, *, ctx: CallContext, scope: Scope, k: int = 8) -> list[SearchHit]:
        words = query.lower().split()
        found = [
            d
            for d in self.docs
            if self._allowed(d, ctx, scope) and any(w in (d.title + " " + d.snippet).lower() for w in words)
        ]
        return found[:k]

    def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        found = []
        for c in self.conflict_list:
            hits = tuple(h for h in c.hits if self._allowed(h, ctx, scope))
            if topic.lower() in c.topic.lower() and hits:
                found.append(Conflict(c.topic, hits, c.summary))
        return found

    def stale(self, *, ctx: CallContext, scope: Scope) -> list[SearchHit]:
        found = [d for d in self.docs if d.stale and self._allowed(d, ctx, scope)]
        return sorted(found, key=lambda d: d.updated_at)

    def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        for d in self.docs:
            if d.doc_id == doc_id and self._allowed(d, ctx, scope):
                return d
        raise KeyError(doc_id)


@dataclass
class FakeGraph:
    claims: dict[str, list[OwnerClaim]]  # entity -> claims, best first

    def who_owns(self, entity: str, *, ctx: CallContext) -> list[OwnerClaim]:
        return self.claims.get(entity, [])


@dataclass
class StaticRegistry:
    coworkers: dict[str, CoworkerConfig]  # bot_user_id -> config

    def by_bot_user_id(self, bot_user_id: str) -> CoworkerConfig:
        return self.coworkers[bot_user_id]


@dataclass
class MemoryAudit:
    entries: list[AuditEntry] = field(default_factory=list)
    writes: dict[str, str | None] = field(default_factory=dict)

    def record(self, entry: AuditEntry) -> None:
        self.entries.append(entry)

    def claim_write(self, key: str, tool: str, user_id: str) -> WriteClaim:
        if key not in self.writes:
            self.writes[key] = None
            return ("new", None)
        result = self.writes[key]
        return ("running", None) if result is None else ("done", result)

    def finish_write(self, key: str, result: str) -> None:
        self.writes[key] = result

    def release_write(self, key: str) -> None:
        if self.writes.get(key) is None:
            self.writes.pop(key, None)
