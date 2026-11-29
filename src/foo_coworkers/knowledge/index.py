"""Hybrid search with ranking signals, conflicts and live access checks (D-07, D-14).

Search: the top chunks by Postgres full-text rank and by vector distance, both
already filtered by scope and the requester's principals, are fused with reciprocal
rank fusion (RRF), then reweighted per document:

    score = rrf * authority(source) * freshness(age) * activity(links) * trust

Relevance dominates: each signal moves the score by at most about 10%, enough to
order similarly relevant items but never to bury the one that answers the question.
A stale or disputed item stays visible with its flags, so the coworker can show the
conflict instead of silently picking (D-14). Near-duplicates (seven "SaaS review: new
tool for <region> team" tickets) take at most two places, so the canonical page can
surface (D-46). The remaining candidates are checked live in their source, best
first, until ``limit`` pass (D-07); an item the source no longer has, or that is now
restricted, leaves the index.

Conflicts: chat threads disputing an item, wiki runbooks that disagree with their
repo's docs (D-47), and evidence naming more than one owning team.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from math import log1p

from sqlalchemy import ColumnElement, Text, and_, false, func, or_, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.contracts import CallContext, Conflict, Scope, SearchHit, Source
from foo_coworkers.knowledge.access import principals_of
from foo_coworkers.knowledge.claims import REPO_FILES, Disagreement, disagreements
from foo_coworkers.knowledge.connectors import Connector
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.knowledge.ownership import PgOwnershipGraph
from foo_coworkers.knowledge.signals import dispute_line
from foo_coworkers.knowledge.store import delete_documents
from foo_coworkers.knowledge.texts import TEXTS
from foo_coworkers.models import Chunk, Document, Link
from foo_coworkers.observability import tracing
from foo_coworkers.settings import KnowledgeSettings

WORD = re.compile(r"[\w./-]+")
NUMBER = re.compile(r"[\d.,]+[kmb]?")  # "48", "200" (of "$48,200"), "1.2m", "2024"
TITLE_PREFIX: dict[str, re.Pattern[str]] = {
    "redmine": re.compile(r"^#\d+\s+"),  # the ticket number: "#123 "
    "mattermost": re.compile(r"^~[\w-]+:\s*"),  # the channel: "~help-it: "
}
RUNBOOK_TITLE = "Runbook: "  # wiki runbook pages are "Runbook: <service>"


@dataclass(frozen=True)
class RepoDisagreement:
    """A repo file that disagrees with a wiki runbook, and on what."""

    file: Document
    found: list[Disagreement]


def scope_filter(scope: Scope, principals: set[str] | None) -> ColumnElement[bool]:
    """Keeps documents inside ``scope`` and, unless ``principals`` is None (a scheduled
    run), readable by someone holding them."""
    limits: dict[Source, frozenset[str]] = {
        "bookstack": scope.spaces,
        "redmine": scope.projects,
        "gitea": scope.repos,
        "mattermost": scope.channels,
    }
    allowed = [
        and_(Document.source == source, Document.container.in_(sorted(limits[source])))
        if limits[source]
        else Document.source == source
        for source in sorted(scope.sources)
    ]
    condition = or_(*allowed) if allowed else false()
    if principals is None:
        return condition
    return and_(condition, Document.visibility.overlap(sorted(principals)))


def freshness(updated_at: datetime, now: datetime, settings: KnowledgeSettings) -> float:
    """1.0 for new items, falling linearly by ``freshness_drop`` over ``freshness_days``
    (0.95 at four years)."""
    drop = settings.freshness_drop
    return (1 - drop) + drop * max(0.0, 1 - (now - updated_at).days / settings.freshness_days)


def activity(inbound_links: int, settings: KnowledgeSettings) -> float:
    """A little more for items that chat links to often."""
    return 1 + settings.activity * log1p(inbound_links)


def title_words(source: str, title: str) -> set[str]:
    """The words of a title without its ticket number or channel prefix, and without
    numbers ("#123 SaaS review: ..." and "~help-it: Who approves ..." keep only the
    text; "... over $48,200?" and "... over $1.2M?" have the same words)."""
    prefix = TITLE_PREFIX.get(source)
    text = prefix.sub("", title) if prefix else title
    return {word for word in WORD.findall(text.lower()) if not NUMBER.fullmatch(word)}


def near_duplicate(
    source: str, container: str, title: str, hit: SearchHit, settings: KnowledgeSettings
) -> bool:
    """Same source, and the same title words, or mostly the same: "SaaS review: new
    tool for eu-central team" and "... for us-east team". "Mostly the same" counts in
    one container, or anywhere for the sources in ``similar_anywhere`` (chat: the same
    question is asked once per channel)."""
    if source != hit.source:
        return False
    words, hit_words = title_words(source, title), title_words(hit.source, hit.title)
    if words == hit_words:
        return True
    overlap = len(words & hit_words) / len(words | hit_words)
    comparable = container == hit.container or source in settings.similar_anywhere
    return comparable and overlap >= settings.similar_title


class PgKnowledgeIndex:
    def __init__(
        self,
        session: AsyncSession,
        embedder: Embedder,
        connectors: dict[Source, Connector],
        graph: PgOwnershipGraph,
        settings: KnowledgeSettings,
    ) -> None:
        self.session = session
        self.embedder = embedder
        self.connectors = connectors
        self.graph = graph
        self.settings = settings

    # --- KnowledgeIndex -----------------------------------------------------------

    async def search(self, query: str, *, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        with tracing.span(
            "search-index", as_type="retriever", input={"query": query, "limit": limit}
        ) as span:
            hits = await self._ranked(query, ctx, scope, limit)
            span.update(output=[tracing.hit_view(hit) for hit in hits])
        return hits

    async def _ranked(self, query: str, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        """Keyword and vector candidates fused, ranked by authority, freshness, activity and
        trust, then checked live with the source as the requester until ``limit`` pass."""
        settings = self.settings
        condition = await self._filter(ctx, scope)
        candidates = await self._candidates(query, condition)
        docs = {doc.doc_id: doc for doc in await self._docs(list(candidates), condition)}
        disputes = await self._disputes(list(docs), condition)
        now = datetime.now(UTC)
        scored = []
        for doc_id, (rrf, snippet) in candidates.items():
            doc = docs[doc_id]
            trust = (settings.stale if doc.stale else 1.0) * (
                settings.disputed if disputes.get(doc_id) else 1.0
            )
            score = (
                rrf
                * settings.authority[doc.source]
                * freshness(doc.updated_at, now, settings)
                * activity(doc.inbound_links, settings)
                * trust
            )
            scored.append((score, doc_id, snippet))
        scored.sort(reverse=True)
        hits: list[SearchHit] = []
        checks = 0
        for score, doc_id, snippet in scored:
            if len(hits) == limit or checks == settings.max_live_checks:
                break
            doc = docs[doc_id]
            similar = sum(near_duplicate(doc.source, doc.container, doc.title, hit, settings) for hit in hits)
            if similar >= settings.max_similar:
                continue
            checks += 1
            if await self._live_ok(doc, ctx):
                hits.append(_hit(doc, snippet, score, disputes.get(doc_id, ())))
        return hits

    async def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        """Items on ``topic`` that chat disputes, each with its disputing threads; wiki
        runbooks on ``topic`` that their repo's docs contradict; and an ownership
        conflict when the evidence names more than one owning team."""
        hits = await self.search(topic, ctx=ctx, scope=scope, limit=self.settings.conflict_search_results)
        found = [await self._dispute_conflict(topic, hit, ctx, scope) for hit in hits]
        found += [
            await self._runbook_conflict(topic, service, ctx, scope) for service in runbook_services(hits)
        ]
        found.append(await self._ownership_conflict(topic, ctx, scope))
        return [conflict for conflict in found if conflict is not None]

    async def stale(self, *, ctx: CallContext, scope: Scope) -> list[SearchHit]:
        condition = await self._filter(ctx, scope)
        docs = list(
            await self.session.scalars(
                select(Document).where(Document.stale, condition).order_by(Document.updated_at)
            )
        )
        disputes = await self._disputes([doc.doc_id for doc in docs], condition)
        return [
            _hit(doc, doc.body[: self.settings.snippet_chars], 0.0, disputes.get(doc.doc_id, ()))
            for doc in docs
            if await self._live_ok(doc, ctx)
        ]

    async def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        with tracing.span("get-document", as_type="retriever", input={"doc_id": doc_id}) as span:
            condition = await self._filter(ctx, scope)
            docs = await self._docs([doc_id], condition)
            if not docs or not await self._live_ok(docs[0], ctx):
                span.update(status_message="not found, or not readable by the requester")
                raise KeyError(doc_id)
            doc = docs[0]
            hit = _hit(doc, doc.body, 1.0, (await self._disputes([doc_id], condition)).get(doc_id, ()))
            span.update(output=tracing.hit_view(hit))
        return hit

    # --- internals ----------------------------------------------------------------

    async def _filter(self, ctx: CallContext, scope: Scope) -> ColumnElement[bool]:
        principals = None if ctx.is_scheduled else await principals_of(self.session, ctx.username)
        return scope_filter(scope, principals)

    async def _candidates(self, query: str, condition: ColumnElement[bool]) -> dict[str, tuple[float, str]]:
        """doc_id -> (RRF score, text of its best chunk)."""
        any_word = func.replace(func.plainto_tsquery("english", query).cast(Text), "&", "|").cast(TSQUERY)
        in_scope = (
            select(Chunk.doc_id, Chunk.text).join(Document, Document.doc_id == Chunk.doc_id).where(condition)
        )
        lexical = await self.session.execute(
            in_scope.where(Chunk.tsv.op("@@")(any_word))
            .order_by(func.ts_rank_cd(Chunk.tsv, any_word).desc())
            .limit(self.settings.candidates)
        )
        embedding = await self.embedder.query(query)
        vector = await self.session.execute(
            in_scope.order_by(Chunk.embedding.cosine_distance(embedding)).limit(self.settings.candidates)
        )
        fused: dict[str, tuple[float, str]] = {}
        for ranking in (lexical.all(), vector.all()):
            seen: set[str] = set()
            for rank, chunk in enumerate(ranking):
                if chunk.doc_id in seen:
                    continue  # a document counts once per ranking, at its best chunk
                seen.add(chunk.doc_id)
                score, snippet = fused.get(chunk.doc_id, (0.0, chunk.text))
                fused[chunk.doc_id] = (score + 1 / (self.settings.rrf_k + rank + 1), snippet)
        return fused

    async def _docs(self, doc_ids: list[str], condition: ColumnElement[bool]) -> list[Document]:
        found = await self.session.scalars(select(Document).where(Document.doc_id.in_(doc_ids), condition))
        return list(found)

    async def _disputes(
        self, doc_ids: list[str], condition: ColumnElement[bool]
    ) -> dict[str, tuple[str, ...]]:
        """For each doc, the chat threads disputing it that the requester may see,
        newest first. ``condition`` applies to the thread."""
        links = await self.session.execute(
            select(Link.to_doc, Document.doc_id)
            .join(Document, Document.doc_id == Link.from_doc)
            .where(Link.disputes, Link.to_doc.in_(doc_ids), condition)
            .order_by(Document.updated_at.desc())
        )
        found: dict[str, list[str]] = {}
        for disputed, thread in links:
            found.setdefault(disputed, []).append(thread)
        return {doc_id: tuple(threads) for doc_id, threads in found.items()}

    async def _live_ok(self, doc: Document, ctx: CallContext) -> bool:
        username = None if ctx.is_scheduled else ctx.username
        result = await self.connectors[doc.source].check(doc.doc_id, username)
        if result == "gone":
            await delete_documents(self.session, [doc.doc_id])
        return result == "ok"

    async def _readable_hits(self, doc_ids: list[str], ctx: CallContext, scope: Scope) -> list[SearchHit]:
        condition = await self._filter(ctx, scope)
        docs = [doc for doc in await self._docs(doc_ids, condition) if await self._live_ok(doc, ctx)]
        return [_hit(doc, doc.body[: self.settings.snippet_chars], 0.0, ()) for doc in docs]

    async def _dispute_conflict(
        self, topic: str, hit: SearchHit, ctx: CallContext, scope: Scope
    ) -> Conflict | None:
        if not hit.conflicts_with:
            return None
        threads = await self._readable_hits(
            list(hit.conflicts_with[: self.settings.max_disputes_shown]), ctx, scope
        )
        if not threads:
            return None
        threads.sort(key=lambda thread: thread.updated_at, reverse=True)
        latest = threads[0]
        summary = TEXTS.dispute_summary.format(
            latest=latest.updated_at,
            quote=dispute_line(latest.snippet) or latest.title,
            count=len(hit.conflicts_with),
            title=hit.title,
            source=hit.source,
            updated=hit.updated_at,
            state=TEXTS.dispute_stale.format(reason=hit.stale_reason) if hit.stale else "",
        )
        hits = sorted([hit, *threads], key=lambda item: item.updated_at, reverse=True)
        return Conflict(topic=topic, hits=tuple(hits), summary=summary)

    async def _runbook_docs(self, service: str, condition: ColumnElement[bool]) -> list[Document]:
        """The wiki ``Runbook: <service>`` page and the service repo's runbook and credentials docs."""
        wiki = and_(Document.source == "bookstack", Document.title == RUNBOOK_TITLE + service)
        repo = and_(
            Document.source == "gitea",
            func.split_part(Document.container, "/", 2) == service,
            func.split_part(Document.doc_id, ":", 4).in_(REPO_FILES),
        )
        found = await self.session.scalars(
            select(Document).where(condition, or_(wiki, repo)).order_by(Document.doc_id)
        )
        return list(found)

    async def _runbook_conflict(
        self, topic: str, service: str, ctx: CallContext, scope: Scope
    ) -> Conflict | None:
        """The wiki ``Runbook: <service>`` against the service repo's runbook and
        credentials docs, using only what the requester can read (D-47)."""
        docs = await self._runbook_docs(service, await self._filter(ctx, scope))
        page = next((doc for doc in docs if doc.source == "bookstack"), None)
        if page is None:
            return None
        files = [
            RepoDisagreement(doc, found)
            for doc in docs
            if doc.source == "gitea"
            if (found := disagreements(page.body, doc.body))
        ]
        if not files or not await self._live_ok(page, ctx):
            return None
        files = [disagreeing for disagreeing in files if await self._live_ok(disagreeing.file, ctx)]
        if not files:
            return None
        parts = [
            TEXTS.runbook_part.format(
                kind=item.kind,
                wiki=item.wiki.line,
                path=repo_path(disagreeing.file.doc_id),
                repo=item.repo.line,
            )
            for disagreeing in files
            for item in disagreeing.found
        ]
        summary = TEXTS.runbook_summary.format(
            title=page.title,
            updated=page.updated_at,
            state=TEXTS.runbook_stale.format(reason=page.stale_reason) if page.stale else "",
            repo=files[0].file.container,
            parts=TEXTS.runbook_parts_joiner.join(parts),
        )
        snippet_chars = self.settings.snippet_chars
        repo = [
            _hit(disagreeing.file, disagreeing.file.body[:snippet_chars], 0.0, (page.doc_id,))
            for disagreeing in files
        ]
        wiki = _hit(page, page.body[:snippet_chars], 0.0, tuple(hit.doc_id for hit in repo))
        hits = sorted([wiki, *repo], key=lambda hit: hit.updated_at, reverse=True)
        return Conflict(topic=topic, hits=tuple(hits), summary=summary)

    async def _ownership_conflict(self, topic: str, ctx: CallContext, scope: Scope) -> Conflict | None:
        claims = [
            claim
            for claim in await self.graph.who_owns(topic, ctx=ctx)
            if any(item.kind != "assignee" for item in claim.evidence)
        ]
        if len(claims) < 2:
            return None
        hits = await self._readable_hits(await self.graph.evidence_doc_ids(claims[0].entity), ctx, scope)
        if not hits:
            return None
        parts = [
            TEXTS.owner_claim.format(
                who=claim.who,
                kinds=", ".join(sorted({item.kind for item in claim.evidence})),
                state=TEXTS.owner_claim_stale if claim.stale else "",
            )
            for claim in claims
        ]
        summary = TEXTS.owner_summary.format(
            entity=claims[0].entity, claims=TEXTS.owner_claims_joiner.join(parts)
        )
        hits.sort(key=lambda hit: hit.updated_at, reverse=True)
        return Conflict(topic=topic, hits=tuple(hits), summary=summary)


def repo_path(doc_id: str) -> str:
    """The file path in a ``gitea:file:<owner>/<repo>:<path>`` doc id."""
    return doc_id.split(":", 3)[3]


def wiki_runbook_service(hit: SearchHit) -> str | None:
    """The service of a wiki page ``Runbook: <service>``."""
    return hit.title.removeprefix(RUNBOOK_TITLE) if hit.title.startswith(RUNBOOK_TITLE) else None


def repo_runbook_service(hit: SearchHit) -> str | None:
    """The service (the repo name) of a repo runbook or credentials doc."""
    is_runbook = hit.doc_id.startswith("gitea:file:") and repo_path(hit.doc_id) in REPO_FILES
    return hit.container.split("/")[-1] if is_runbook else None


RUNBOOK_SERVICE: dict[str, Callable[[SearchHit], str | None]] = {
    "bookstack": wiki_runbook_service,
    "gitea": repo_runbook_service,
}
"""Per source, how to tell which service a runbook hit is about (None: not a runbook)."""


def runbook_services(hits: list[SearchHit]) -> list[str]:
    """Services whose wiki runbook or repo runbook/credentials doc is among ``hits``."""
    services: list[str] = []
    for hit in hits:
        service_of = RUNBOOK_SERVICE.get(hit.source)
        service = service_of(hit) if service_of else None
        if service is not None and service not in services:
            services.append(service)
    return services


def _hit(doc: Document, snippet: str, score: float, conflicts_with: tuple[str, ...]) -> SearchHit:
    return SearchHit(
        doc_id=doc.doc_id,
        source=doc.source,
        container=doc.container,
        url=doc.url,
        title=doc.title,
        snippet=snippet,
        updated_at=doc.updated_at,
        owner=doc.owner,
        visibility=frozenset(doc.visibility),
        score=score,
        stale=doc.stale,
        stale_reason=doc.stale_reason,
        conflicts_with=conflicts_with,
    )
