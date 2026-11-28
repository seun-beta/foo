"""In-memory stand-ins for the knowledge layer (WS-1) and the coworker registry (WS-3),
used by the tests and by the servers' dev wiring until the real ones are merged.

The fake access model: each user holds a set of principals (``public`` always); a DM's
readers are the requester, a private channel's are its listed members, and a public
channel's are every user the fake knows (the whole team).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from foo_coworkers.contracts import (
    PUBLIC,
    AuditEntry,
    CallContext,
    Conflict,
    CoworkerConfig,
    Evidence,
    OwnerClaim,
    Principal,
    Scope,
    SearchHit,
    Visibility,
)
from foo_coworkers.mcp.audit import WriteClaim
from foo_coworkers.settings import LOCAL

DEV_REGISTRY = LOCAL / "mcp_dev_coworkers.json"
"""The coworkers our dev servers know, until WS-3's registry is wired in (gitignored)."""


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


def coworker_from_json(bot_user_id: str, data: Mapping[str, Any]) -> CoworkerConfig:
    scope = data["scope"]
    return CoworkerConfig(
        name=data["name"],
        bot_user_id=bot_user_id,
        owner=data["owner"],
        scope=Scope(
            sources=frozenset(scope["sources"]),
            spaces=frozenset(scope.get("spaces", [])),
            projects=frozenset(scope.get("projects", [])),
            repos=frozenset(scope.get("repos", [])),
            channels=frozenset(scope.get("channels", [])),
        ),
    )


def load_registry(path: Path) -> StaticRegistry:
    """``{"<bot_user_id>": {"name", "owner", "scope": {"sources": [...], ...}}}``"""
    data = json.loads(path.read_text())
    return StaticRegistry({bot: coworker_from_json(bot, cfg) for bot, cfg in data.items()})


# --- Demo data for the dev servers --------------------------------------------------------


def _doc(
    doc_id: str,
    source: Any,
    container: str,
    title: str,
    text: str,
    visibility: Iterable[Principal],
    updated: str,
    **extra: Any,
) -> SearchHit:
    return SearchHit(
        doc_id=doc_id,
        source=source,
        container=container,
        url=f"http://localhost/{source}/{doc_id}",
        title=title,
        snippet=text,
        updated_at=datetime.fromisoformat(updated).replace(tzinfo=UTC),
        owner=None,
        visibility=frozenset(visibility),
        score=1.0,
        **extra,
    )


def demo_knowledge() -> tuple[FakeAccess, FakeIndex, FakeGraph]:
    """A handful of documents that show each rule: public, engineering-only, denylisted,
    and a stale/current conflict, plus ownership evidence that is partly engineering-only.
    lee.kowalski is in Redmine ``eng``; ada.ali is not.
    The coworker's scope must include bookstack and redmine to see them."""
    access = FakeAccess(
        principals={
            "lee.kowalski": frozenset({PUBLIC, "redmine:project:eng"}),
            "ada.ali": frozenset({PUBLIC}),
        }
    )
    old = _doc(
        "bookstack:page:7",
        "bookstack",
        "company-policies",
        "Customer data residency (2024)",
        "All customer data is stored in us-east.",
        [PUBLIC],
        "2024-03-01",
        stale=True,
        stale_reason="approved 2024; superseded",
        conflicts_with=("redmine:issue:812",),
    )
    new = _doc(
        "redmine:issue:812",
        "redmine",
        "legal",
        "Data residency update",
        "Customers are now served from eu-west and eu-central.",
        [PUBLIC],
        "2026-10-02",
        conflicts_with=("bookstack:page:7",),
    )
    docs = [
        old,
        new,
        _doc(
            "redmine:issue:4401",
            "redmine",
            "eng",
            "Checkout payment retry runbook",
            "Retry the payment webhook with the idempotency key; data residency is eu-west.",
            ["redmine:project:eng"],
            "2026-11-01",
        ),
        # Marked public as if the index had missed the denylist: the server must still drop it.
        _doc(
            "bookstack:page:88",
            "bookstack",
            "people-ops-confidential",
            "Compensation bands 2027 (data residency of HR files)",
            "Confidential.",
            [PUBLIC],
            "2026-09-01",
        ),
    ]
    conflicts = [Conflict("data residency", (new, old), "2024 policy says us-east; 2026 update says EU.")]
    codeowners = "http://localhost:3000/foo/billing/src/branch/main/CODEOWNERS"
    catalog = "http://localhost:6875/books/engineering-handbook"
    graph = FakeGraph(
        {
            "billing": [
                OwnerClaim(
                    "billing",
                    "team-eng-billing",
                    (
                        Evidence(
                            "codeowners",
                            codeowners,
                            "* @foo/team-eng-billing",
                            frozenset({"redmine:project:eng"}),
                        ),
                        Evidence(
                            "chat",
                            "http://localhost:8065/foo/pl/demo",
                            "billing is ours now",
                            frozenset({PUBLIC}),
                        ),
                    ),
                    0.9,
                    channel="team-eng-billing",
                ),
                OwnerClaim(
                    "billing",
                    "team-atlas",
                    (Evidence("catalog", catalog, "catalog", frozenset({PUBLIC}), True),),
                    0.2,
                    stale=True,
                ),
            ]
        }
    )
    return access, FakeIndex(access, docs, conflicts), graph
