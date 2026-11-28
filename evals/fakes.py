"""Stand-ins for WS-1's knowledge layer, built from the read-only snapshot in
``.local/snapshot`` (made by the foo-env skill's ``snapshot.py``). They exist so the eval
harness and the scheduler can run before WS-1 merges; the lead replaces them with the
real ``KnowledgeIndex``, ``OwnershipGraph`` and ``AccessChecker``.

They are deliberately crude: keyword search over wiki pages and repo runbooks, staleness
from the planted "Last reviewed: 2024" / dc1 markers, ownership from CODEOWNERS, README
and the service catalog. Passing evals against them proves the harness runs, not that
retrieval is good.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from foo_coworkers.contracts import (
    PUBLIC,
    CallContext,
    Conflict,
    Evidence,
    OwnerClaim,
    Principal,
    Scope,
    SearchHit,
    Visibility,
)
from foo_coworkers.settings import LOCAL

SNAPSHOT = LOCAL / "snapshot"
BOOKSTACK = "http://localhost:6875"
GITEA = "http://localhost:3000"
CATALOG_URL = f"{BOOKSTACK}/books/engineering-handbook/page/service-catalog"
REPO_DOCS_DATE = datetime(2026, 11, 28, tzinfo=UTC)  # the snapshot has no file dates
STALE_MARKERS = (
    (re.compile(r"\bdc1\b"), "points at dc1, which was decommissioned"),
    (re.compile(r"last reviewed: 2024", re.I), "last reviewed in 2024"),
    (re.compile(r"last reviewed two years ago", re.I), "last reviewed two years ago"),
)
CONFIDENTIAL_ROLE: Principal = "bookstack:role:people-ops"


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def stale_reason(text: str) -> str | None:
    reasons = [why for pattern, why in STALE_MARKERS if pattern.search(text)]
    return "; ".join(reasons) or None


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9$.,]+", text.lower()) if len(w) >= 3}


def load_docs(snapshot: Path = SNAPSHOT) -> list[SearchHit]:
    docs = []
    for line in (snapshot / "pages.jsonl").read_text().splitlines():
        p = json.loads(line)
        book = slugify(p["book"])
        reason = stale_reason(p["text"])
        visibility: Visibility = frozenset(
            {CONFIDENTIAL_ROLE if book == "people-ops-confidential" else PUBLIC}
        )
        docs.append(
            SearchHit(
                doc_id=f"bookstack:{p['slug']}",
                source="bookstack",
                container=book,
                url=f"{BOOKSTACK}/books/{book}/page/{p['slug']}",
                title=p["name"],
                snippet=p["text"],
                updated_at=datetime.fromisoformat(p["updated"]).replace(tzinfo=UTC),
                owner=p["owner"],
                visibility=visibility,
                score=0.0,
                stale=reason is not None,
                stale_reason=reason,
            )
        )
    for line in (snapshot / "repos.jsonl").read_text().splitlines():
        r = json.loads(line)
        text = r["files"].get("docs/runbook.md")
        if text is None:
            continue
        reason = stale_reason(text)
        docs.append(
            SearchHit(
                doc_id=f"gitea:{r['repo']}:docs/runbook.md",
                source="gitea",
                container=r["repo"],
                url=f"{GITEA}/{r['repo']}/src/branch/main/docs/runbook.md",
                title=f"{r['repo']} docs/runbook.md",
                snippet=text,
                updated_at=REPO_DOCS_DATE,
                owner=codeowner(r["files"].get("CODEOWNERS", "")),
                visibility=frozenset({f"gitea:repo:{r['repo']}"}),
                score=0.0,
                stale=reason is not None,
                stale_reason=reason,
            )
        )
    return docs


class SnapshotIndex:
    def __init__(self, docs: list[SearchHit]) -> None:
        self.docs = docs

    def search(self, query: str, *, ctx: CallContext, scope: Scope, k: int = 8) -> list[SearchHit]:
        terms = _words(query)
        scored = []
        for d in self.docs:
            if not scope.allows(d.source, d.container):
                continue
            score = len(terms & _words(d.title + " " + d.snippet)) + 2 * len(terms & _words(d.title))
            if score:
                scored.append((score, d))
        scored.sort(key=lambda pair: -pair[0])
        return [_with_score(d, s) for s, d in scored[:k]]

    def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        hits = self.search(topic, ctx=ctx, scope=scope, k=8)
        stale = [h for h in hits if h.stale]
        fresh = [h for h in hits if not h.stale]
        if not stale or not fresh:
            return []
        both = sorted(stale[:1] + fresh[:1], key=lambda h: h.updated_at, reverse=True)
        return [Conflict(topic=topic, hits=tuple(both), summary=f"{stale[0].title} looks stale")]

    def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        for d in self.docs:
            if d.doc_id == doc_id and scope.allows(d.source, d.container):
                return d
        raise KeyError(doc_id)


def _with_score(hit: SearchHit, score: float) -> SearchHit:
    return replace(hit, score=score)


def codeowner(codeowners: str) -> str | None:
    m = re.search(r"^\*\s+@foo/(\S+)", codeowners, re.M)
    return m.group(1) if m else None


class SnapshotOwnership:
    """CODEOWNERS beats the service catalog (D-13). The README is left out: contracts
    ``Evidence.kind`` has no "readme" kind yet."""

    def __init__(self, snapshot: Path = SNAPSHOT) -> None:
        self.codeowners: dict[str, str | None] = {}
        for line in (snapshot / "repos.jsonl").read_text().splitlines():
            r = json.loads(line)
            self.codeowners[r["repo"].split("/")[1]] = codeowner(r["files"].get("CODEOWNERS", ""))
        self.catalog: dict[str, str] = {}
        for line in (snapshot / "pages.jsonl").read_text().splitlines():
            p = json.loads(line)
            if p["slug"] == "service-catalog":
                for service, owner in re.findall(r"^\| (\S+) \| (\S+) \|", p["text"], re.M):
                    self.catalog[service] = owner

    def who_owns(self, entity: str, *, ctx: CallContext) -> list[OwnerClaim]:
        votes: dict[str, list[tuple[float, Evidence]]] = {}
        owner = self.codeowners.get(entity)
        if owner:
            ev = Evidence("codeowners", f"{GITEA}/foo/{entity}/src/branch/main/CODEOWNERS", owner)
            votes.setdefault(owner, []).append((0.8, ev))
        if entity in self.catalog:
            ev = Evidence("catalog", CATALOG_URL, f"catalog: {self.catalog[entity]}", stale=True)
            votes.setdefault(self.catalog[entity], []).append((0.2, ev))
        claims = [
            OwnerClaim(
                entity=entity,
                who=who,
                evidence=tuple(e for _, e in items),
                confidence=round(sum(w for w, _ in items), 2),
                channel=who if who.startswith("team-eng-") else None,
                stale=all(e.stale for _, e in items),
            )
            for who, items in votes.items()
        ]
        return sorted(claims, key=lambda c: -c.confidence)


class SnapshotAccess:
    """Readers are just the requester (DM semantics); everyone holds ``public`` and the
    Gitea repo principals; nobody here holds the People Ops role."""

    def readers(self, ctx: CallContext) -> set[str]:
        return {ctx.username}

    def all_can_read(self, readers: set[str], visibility: Visibility) -> bool:
        return any(p == PUBLIC or p.startswith("gitea:repo:") for p in visibility)
