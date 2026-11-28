"""Hybrid search with ranking signals, conflicts and live access checks (D-07, D-14).

Search: the top chunks by Postgres full-text rank and by vector distance, both
already filtered by scope and the requester's principals, are fused with reciprocal
rank fusion (RRF), then reweighted per document:

    score = rrf * authority(source) * freshness(age) * activity(links) * trust

Relevance dominates: each signal moves the score by at most about 10%, enough to
order similarly relevant items but never to bury the one that answers the question.
A stale or disputed item stays visible with its flags, so the coworker can show the
conflict instead of silently picking (D-14). Each
candidate is then checked live in its source, best first, until ``k`` pass (D-07);
an item the source no longer has, or that is now restricted, leaves the index.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from math import log1p
from typing import Any

from foo_coworkers.contracts import CallContext, Conflict, Scope, SearchHit, Source
from foo_coworkers.knowledge.access import principals_of
from foo_coworkers.knowledge.connectors import Connector
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.knowledge.ownership import PgOwnershipGraph
from foo_coworkers.knowledge.signals import dispute_line
from foo_coworkers.knowledge.store import Conn, delete_document

RRF_K = 60
CANDIDATES = 50
AUTHORITY: dict[str, float] = {"bookstack": 1.0, "gitea": 1.0, "redmine": 0.98, "mattermost": 0.96}
STALE = 0.9
DISPUTED = 0.95
MAX_LIVE_CHECKS = 30
MAX_DISPUTES_SHOWN = 5
SNIPPET_CHARS = 400

DOC_FIELDS = (
    "d.doc_id, d.source, d.container, d.url, d.title, d.body, d.updated_at, d.owner, d.visibility,"
    " d.stale, d.stale_reason, d.inbound_links"
)


@dataclass(frozen=True)
class Filter:
    """SQL that keeps documents (alias ``d``) inside a scope and, unless the run is
    scheduled, readable by the requester."""

    sql: str
    params: dict[str, Any]


def scope_filter(scope: Scope, principals: set[str] | None) -> Filter:
    limits: dict[Source, frozenset[str]] = {
        "bookstack": scope.spaces,
        "redmine": scope.projects,
        "gitea": scope.repos,
        "mattermost": scope.channels,
    }
    whole = sorted(s for s in scope.sources if not limits[s])
    pairs = sorted(f"{s}|{c}" for s in scope.sources for c in limits[s])
    sql = "(d.source = any(%(whole)s::text[]) or d.source || '|' || d.container = any(%(pairs)s::text[]))"
    params: dict[str, Any] = {"whole": whole, "pairs": pairs}
    if principals is not None:
        sql += " and d.visibility && %(principals)s::text[]"
        params["principals"] = sorted(principals)
    return Filter(sql, params)


def freshness(updated_at: datetime, now: datetime) -> float:
    """1.0 for new items, falling linearly to 0.95 at four years."""
    return 0.95 + 0.05 * max(0.0, 1 - (now - updated_at).days / 1460)


def activity(inbound_links: int) -> float:
    """A little more for items that chat links to often."""
    return 1 + 0.02 * log1p(inbound_links)


class PgKnowledgeIndex:
    def __init__(
        self, conn: Conn, embedder: Embedder, connectors: dict[Source, Connector], graph: PgOwnershipGraph
    ) -> None:
        self.conn = conn
        self.embedder = embedder
        self.connectors = connectors
        self.graph = graph

    # --- KnowledgeIndex -----------------------------------------------------------

    def search(self, query: str, *, ctx: CallContext, scope: Scope, k: int = 8) -> list[SearchHit]:
        filt = self._filter(ctx, scope)
        candidates = self._candidates(query, filt)
        rows = {r[0]: r for r in self._rows(list(candidates), filt)}
        disputes = self._disputes(list(rows), filt)
        now = datetime.now(UTC)
        scored = []
        for doc_id, (rrf, snippet) in candidates.items():
            row = rows[doc_id]
            trust = (STALE if row[9] else 1.0) * (DISPUTED if disputes.get(doc_id) else 1.0)
            score = rrf * AUTHORITY[row[1]] * freshness(row[6], now) * activity(row[11]) * trust
            scored.append((score, doc_id, snippet))
        scored.sort(reverse=True)
        hits: list[SearchHit] = []
        for score, doc_id, snippet in scored[:MAX_LIVE_CHECKS]:
            if len(hits) == k:
                break
            if self._live_ok(rows[doc_id], ctx):
                hits.append(_hit(rows[doc_id], snippet, score, disputes.get(doc_id, ())))
        return hits

    def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        """Items on ``topic`` that chat disputes, each with its disputing threads, plus
        an ownership conflict when the evidence names more than one owning team."""
        found = [
            self._dispute_conflict(topic, hit, ctx, scope)
            for hit in self.search(topic, ctx=ctx, scope=scope, k=10)
        ]
        found.append(self._ownership_conflict(topic, ctx, scope))
        return [c for c in found if c is not None]

    def stale(self, *, ctx: CallContext, scope: Scope) -> list[SearchHit]:
        filt = self._filter(ctx, scope)
        rows = self.conn.execute(
            f"select {DOC_FIELDS} from knowledge.documents d where d.stale and {filt.sql}"
            " order by d.updated_at",
            filt.params,
        ).fetchall()
        disputes = self._disputes([r[0] for r in rows], filt)
        return [
            _hit(r, r[5][:SNIPPET_CHARS], 0.0, disputes.get(r[0], ())) for r in rows if self._live_ok(r, ctx)
        ]

    def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        filt = self._filter(ctx, scope)
        rows = self._rows([doc_id], filt)
        if not rows or not self._live_ok(rows[0], ctx):
            raise KeyError(doc_id)
        return _hit(rows[0], rows[0][5], 1.0, self._disputes([doc_id], filt).get(doc_id, ()))

    # --- internals ----------------------------------------------------------------

    def _filter(self, ctx: CallContext, scope: Scope) -> Filter:
        principals = None if ctx.is_scheduled else principals_of(self.conn, ctx.username)
        return scope_filter(scope, principals)

    def _candidates(self, query: str, filt: Filter) -> dict[str, tuple[float, str]]:
        """doc_id -> (RRF score, text of its best chunk)."""
        lexical = self.conn.execute(
            "with q as (select replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery as q)"
            " select c.doc_id, c.text from knowledge.chunks c join knowledge.documents d using (doc_id), q"
            f" where c.tsv @@ q.q and {filt.sql} order by ts_rank_cd(c.tsv, q.q) desc limit {CANDIDATES}",
            {"query": query, **filt.params},
        ).fetchall()
        vector = self.conn.execute(
            "select c.doc_id, c.text from knowledge.chunks c join knowledge.documents d using (doc_id)"
            f" where {filt.sql} order by c.embedding <=> %(embedding)s::vector limit {CANDIDATES}",
            {"embedding": _vector(self.embedder.query(query)), **filt.params},
        ).fetchall()
        fused: dict[str, tuple[float, str]] = {}
        for ranking in (lexical, vector):
            seen: set[str] = set()
            for rank, (doc_id, text) in enumerate(ranking):
                if doc_id in seen:
                    continue  # a document counts once per ranking, at its best chunk
                seen.add(doc_id)
                score, snippet = fused.get(doc_id, (0.0, text))
                fused[doc_id] = (score + 1 / (RRF_K + rank + 1), snippet)
        return fused

    def _rows(self, doc_ids: list[str], filt: Filter) -> list[Any]:
        return self.conn.execute(
            f"select {DOC_FIELDS} from knowledge.documents d"
            f" where d.doc_id = any(%(ids)s::text[]) and {filt.sql}",
            {"ids": doc_ids, **filt.params},
        ).fetchall()

    def _disputes(self, doc_ids: list[str], filt: Filter) -> dict[str, tuple[str, ...]]:
        """For each doc, the chat threads disputing it that the requester may see,
        newest first."""
        rows = self.conn.execute(
            "select l.to_doc, d.doc_id from knowledge.links l"
            " join knowledge.documents d on d.doc_id = l.from_doc"
            f" where l.disputes and l.to_doc = any(%(ids)s::text[]) and {filt.sql}"
            " order by d.updated_at desc",
            {"ids": doc_ids, **filt.params},
        ).fetchall()
        found: dict[str, list[str]] = {}
        for to_doc, from_doc in rows:
            found.setdefault(to_doc, []).append(from_doc)
        return {k: tuple(v) for k, v in found.items()}

    def _live_ok(self, row: Any, ctx: CallContext) -> bool:
        username = None if ctx.is_scheduled else ctx.username
        result = self.connectors[row[1]].check(row[0], username)
        if result == "gone":
            delete_document(self.conn, row[0])
        return result == "ok"

    def _readable_hits(self, doc_ids: list[str], ctx: CallContext, scope: Scope) -> list[SearchHit]:
        filt = self._filter(ctx, scope)
        rows = [r for r in self._rows(doc_ids, filt) if self._live_ok(r, ctx)]
        return [_hit(r, r[5][:SNIPPET_CHARS], 0.0, ()) for r in rows]

    def _dispute_conflict(
        self, topic: str, hit: SearchHit, ctx: CallContext, scope: Scope
    ) -> Conflict | None:
        if not hit.conflicts_with:
            return None
        threads = self._readable_hits(list(hit.conflicts_with[:MAX_DISPUTES_SHOWN]), ctx, scope)
        if not threads:
            return None
        threads.sort(key=lambda h: h.updated_at, reverse=True)
        quote = dispute_line(threads[0].snippet) or threads[0].title
        state = f"; stale: {hit.stale_reason}" if hit.stale else ""
        summary = (
            f'"{hit.title}" ({hit.source}, updated {hit.updated_at:%Y-%m-%d}{state}) is disputed in'
            f" {len(hit.conflicts_with)} chat thread(s); latest {threads[0].updated_at:%Y-%m-%d}: {quote}"
        )
        hits = sorted([hit, *threads], key=lambda h: h.updated_at, reverse=True)
        return Conflict(topic=topic, hits=tuple(hits), summary=summary)

    def _ownership_conflict(self, topic: str, ctx: CallContext, scope: Scope) -> Conflict | None:
        claims = [
            c for c in self.graph.who_owns(topic, ctx=ctx) if any(e.kind != "assignee" for e in c.evidence)
        ]
        if len(claims) < 2:
            return None
        doc_ids = self.conn.execute(
            "select distinct doc_id from knowledge.ownership_evidence"
            " where entity = %s and kind in ('codeowners', 'readme', 'catalog')",
            (claims[0].entity,),
        ).fetchall()
        hits = self._readable_hits([r[0] for r in doc_ids], ctx, scope)
        if not hits:
            return None
        parts = [
            f"{c.who} ({', '.join(sorted({e.kind for e in c.evidence}))}{', stale' if c.stale else ''})"
            for c in claims
        ]
        summary = f"Owner of {claims[0].entity} disagrees: " + " vs ".join(parts)
        hits.sort(key=lambda h: h.updated_at, reverse=True)
        return Conflict(topic=topic, hits=tuple(hits), summary=summary)


def _vector(values: Any) -> str:
    return "[" + ",".join(map(str, values.tolist())) + "]"


def _hit(row: Any, snippet: str, score: float, conflicts_with: tuple[str, ...]) -> SearchHit:
    doc_id, source, container, url, title, _, updated_at, owner, visibility, stale, stale_reason, _ = row
    return SearchHit(
        doc_id=doc_id,
        source=source,
        container=container,
        url=url,
        title=title,
        snippet=snippet,
        updated_at=updated_at,
        owner=owner,
        visibility=frozenset(visibility),
        score=score,
        stale=stale,
        stale_reason=stale_reason,
        conflicts_with=conflicts_with,
    )
