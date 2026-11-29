"""Ownership graph (D-13): who owns a service, weighted by evidence.

Evidence is rebuilt from the indexed documents after every crawl, strongest first
(the weights, their half-life and the other numbers: ``ownership`` in settings.yaml):

- CODEOWNERS: the current truth; ``# was: @org/team (team dissolved)`` comments mark
  dissolved teams;
- the repo README's "Owned by **team**" line;
- the Service Catalog wiki table;
- chat threads that mention the service, an ownership word and a claimed owner, or
  that dispute that owner ("I don't think that team exists anymore");
- the team channel ``team-eng-<service>`` (chat): weak, but people without a Gitea
  account can see it, so they don't end up with only the stale catalog (D-48);
- Redmine assignees of issues that name the service (each one: a person who works on
  it, not an owning team).

Weights halve with age. README and catalog evidence is stale when it names a team
that no longer exists (no Gitea team or channel of that name) or when CODEOWNERS says
otherwise (the D-13 order: CODEOWNERS > README > catalog); a claim resting only on
stale evidence is stale. Evidence keeps its document's visibility, so a requester
only sees claims backed by what they can read.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from math import prod

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.contracts import CallContext, Evidence, EvidenceKind, OwnerClaim
from foo_coworkers.knowledge.access import principals_of
from foo_coworkers.knowledge.texts import TEXTS
from foo_coworkers.models import Document, Group, OwnershipEvidence
from foo_coworkers.observability import tracing
from foo_coworkers.settings import OwnershipSettings

OWNED_BY = re.compile(r"owned by\s+\**@?([\w./-]+?)\**[\s.]", re.IGNORECASE)
DISSOLVED = re.compile(r"@[\w-]+/([\w-]+)\s*\((?:team )?dissolved\)", re.IGNORECASE)
OWNERSHIP_WORD = re.compile(r"\bown(?:s|er|ed|ership)?\b", re.IGNORECASE)
DOUBT = re.compile(
    r"don't think|doesn't exist|does not exist|anymore|out of date|says something else|dissolved|no longer",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class EvidenceRow:
    """One row of ``knowledge.ownership_evidence``: one piece of evidence that ``who``
    owns ``entity``."""

    entity: str
    who: str
    kind: EvidenceKind
    url: str
    detail: str
    weight: float
    stale: bool
    disputes: bool
    visibility: list[str]
    doc_id: str


EVIDENCE_COLUMNS = tuple(getattr(OwnershipEvidence, field.name) for field in fields(EvidenceRow))


@dataclass(frozen=True)
class DocRow:
    """What the evidence rules need of an indexed document."""

    doc_id: str
    source: str
    container: str
    url: str
    title: str
    body: str
    updated_at: datetime
    owner: str | None
    visibility: list[str]
    stale_reason: str | None


DOC_COLUMNS = tuple(getattr(Document, field.name) for field in fields(DocRow))


def mentions(name: str, text: str) -> bool:
    """``name`` appears as a whole hyphenated word ("billing" not in "team-eng-billing")."""
    return re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.IGNORECASE) is not None


def codeowners(body: str) -> tuple[list[str], set[str]]:
    """Owners named by the rules, and teams the comments say were dissolved."""
    owners: list[str] = []
    dissolved: set[str] = set()
    for line in body.splitlines():
        line = line.strip()
        if line.startswith("#"):
            dissolved.update(DISSOLVED.findall(line))
        elif line:
            for owner in line.split()[1:]:
                name = owner.lstrip("@").split("/")[-1]
                if name not in owners:
                    owners.append(name)
    return owners, dissolved


def catalog_rows(body: str) -> list[tuple[str, str]]:
    """(service, owner) pairs from a Markdown table with Service and Owner columns."""
    rows: list[tuple[str, str]] = []
    columns: list[str] = []
    for line in body.splitlines():
        if not line.startswith("|"):
            columns = []
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not columns:
            columns = [cell.lower() for cell in cells]
        elif "service" in columns and "owner" in columns and not set(cells[0]) <= set("-: "):
            rows.append((cells[columns.index("service")], cells[columns.index("owner")]))
    return rows


def _row(
    doc: DocRow,
    entity: str,
    who: str,
    kind: EvidenceKind,
    detail: str,
    now: datetime,
    settings: OwnershipSettings,
    disputes: bool = False,
) -> EvidenceRow:
    weight = settings.weights[kind] * 0.5 ** ((now - doc.updated_at).days / settings.half_life_days)
    return EvidenceRow(
        entity, who, kind, doc.url, detail, weight, False, disputes, doc.visibility, doc.doc_id
    )


def is_codeowners(doc: DocRow) -> bool:
    return doc.doc_id.startswith("gitea:file:") and doc.title.endswith(": CODEOWNERS")


def codeowners_evidence(doc: DocRow, now: datetime, settings: OwnershipSettings) -> list[EvidenceRow]:
    """CODEOWNERS: every owner its rules name owns the repo's service."""
    if not is_codeowners(doc):
        return []
    owners, _ = codeowners(doc.body)
    entity = doc.container.split("/")[-1]
    return [
        _row(
            doc,
            entity,
            owner,
            "codeowners",
            TEXTS.codeowners_detail.format(repo=doc.container, owner=owner),
            now,
            settings,
        )
        for owner in owners
    ]


def readme_evidence(doc: DocRow, now: datetime, settings: OwnershipSettings) -> list[EvidenceRow]:
    """The repo README's "Owned by **team**" lines."""
    if not (doc.doc_id.startswith("gitea:file:") and doc.title.endswith(": README.md")):
        return []
    entity = doc.container.split("/")[-1]
    return [
        _row(
            doc, entity, who, "readme", TEXTS.readme_detail.format(repo=doc.container, who=who), now, settings
        )
        for who in OWNED_BY.findall(doc.body)
    ]


def catalog_evidence(doc: DocRow, now: datetime, settings: OwnershipSettings) -> list[EvidenceRow]:
    """Wiki tables with Service and Owner columns (the Service Catalog)."""
    if doc.source != "bookstack":
        return []
    note = TEXTS.catalog_note.format(reason=doc.stale_reason) if doc.stale_reason else ""
    return [
        _row(
            doc,
            service,
            who,
            "catalog",
            TEXTS.catalog_detail.format(title=doc.title, note=note, service=service, who=who),
            now,
            settings,
        )
        for service, who in catalog_rows(doc.body)
    ]


def assignee_evidence(
    doc: DocRow, claimed: dict[str, set[str]], now: datetime, settings: OwnershipSettings
) -> list[EvidenceRow]:
    """The assignee of a Redmine issue whose title names a claimed service."""
    if not (doc.source == "redmine" and doc.owner):
        return []
    return [
        _row(doc, entity, doc.owner, "assignee", TEXTS.assignee_detail.format(title=doc.title), now, settings)
        for entity in sorted(entity for entity in claimed if mentions(entity, doc.title))
    ]


def chat_evidence(
    doc: DocRow, claimed: dict[str, set[str]], now: datetime, settings: OwnershipSettings
) -> list[EvidenceRow]:
    """A chat thread with an ownership word that names a claimed service and one of its
    claimed owners; it disputes that owner when it sounds doubtful."""
    if not (doc.source == "mattermost" and OWNERSHIP_WORD.search(doc.body)):
        return []
    disputes = DOUBT.search(doc.body) is not None
    first_line = doc.body.splitlines()[0][: settings.chat_detail_chars]
    detail = (TEXTS.chat_disputes_detail if disputes else TEXTS.chat_says_detail).format(line=first_line)
    return [
        _row(doc, entity, who, "chat", detail, now, settings, disputes)
        for entity in sorted(entity for entity in claimed if mentions(entity, doc.body))
        for who in sorted(who for who in claimed[entity] if mentions(who, doc.body))
    ]


DOCUMENT_EVIDENCE: tuple[Callable[[DocRow, datetime, OwnershipSettings], list[EvidenceRow]], ...] = (
    codeowners_evidence,
    readme_evidence,
    catalog_evidence,
)
"""Evidence read from one document alone."""

MENTION_EVIDENCE: tuple[
    Callable[[DocRow, dict[str, set[str]], datetime, OwnershipSettings], list[EvidenceRow]], ...
] = (
    assignee_evidence,
    chat_evidence,
)
"""Evidence from documents that mention an entity (and owner) the documents above claim."""


def dissolved_teams(docs: list[DocRow]) -> set[str]:
    """Teams a CODEOWNERS comment says were dissolved."""
    dissolved: set[str] = set()
    for doc in docs:
        if is_codeowners(doc):
            _, gone = codeowners(doc.body)
            dissolved |= gone
    return dissolved


def build_evidence(
    docs: list[DocRow], groups: set[str], now: datetime, settings: OwnershipSettings
) -> list[EvidenceRow]:
    rows = [row for doc in docs for evidence in DOCUMENT_EVIDENCE for row in evidence(doc, now, settings)]
    claimed: dict[str, set[str]] = {}
    for row in rows:
        claimed.setdefault(row.entity, set()).add(row.who)
    rows += team_channel_rows(docs, claimed, now, settings)
    rows += [
        row for doc in docs for evidence in MENTION_EVIDENCE for row in evidence(doc, claimed, now, settings)
    ]
    current: dict[str, set[str]] = {}
    for row in rows:
        if row.kind == "codeowners":
            current.setdefault(row.entity, set()).add(row.who)
    dissolved = dissolved_teams(docs)
    return [_mark_stale(row, current.get(row.entity, set()), groups, dissolved) for row in rows]


def team_channel_rows(
    docs: list[DocRow], claimed: dict[str, set[str]], now: datetime, settings: OwnershipSettings
) -> list[EvidenceRow]:
    """Chat evidence that the service's team channel exists: Foo's engineering teams
    talk in ``team-eng-<service>`` (the same name as the Gitea team and CODEOWNERS).
    The evidence is the channel's newest indexed thread, so it carries that channel's
    visibility and ages with its activity; people without a Gitea account can see it
    (D-48)."""
    newest: dict[str, DocRow] = {}
    for doc in docs:
        if doc.source == "mattermost" and (
            doc.container not in newest or doc.updated_at > newest[doc.container].updated_at
        ):
            newest[doc.container] = doc
    rows: list[EvidenceRow] = []
    for entity in sorted(claimed):
        team = f"team-eng-{entity}"
        if team not in newest:
            continue
        thread = newest[team]
        detail = TEXTS.team_channel_detail.format(team=team, active=thread.updated_at)
        url = thread.url.split("/pl/")[0] + f"/channels/{team}"
        rows.append(replace(_row(thread, entity, team, "chat", detail, now, settings), url=url))
    return rows


def _mark_stale(row: EvidenceRow, current: set[str], groups: set[str], dissolved: set[str]) -> EvidenceRow:
    """Flag a README or catalog entry whose team is gone or that CODEOWNERS contradicts. The
    reason names no other document's content: the requester may not be able to read
    the CODEOWNERS file."""
    if row.kind not in ("readme", "catalog"):
        return row
    reasons = []
    if row.who in dissolved:
        reasons.append(TEXTS.stale_dissolved.format(who=row.who))
    elif row.who not in groups:
        reasons.append(TEXTS.stale_no_such_team.format(who=row.who))
    if current and row.who not in current:
        reasons.append(TEXTS.stale_contradicted)
    if not reasons:
        return row
    detail = TEXTS.stale_detail.format(detail=row.detail, reasons=TEXTS.stale_reasons_joiner.join(reasons))
    return replace(row, detail=detail, stale=True)


async def rebuild(session: AsyncSession, now: datetime, settings: OwnershipSettings) -> int:
    docs = [DocRow(**row._asdict()) for row in await session.execute(select(*DOC_COLUMNS))]
    groups = set(await session.scalars(select(Group.name)))
    rows = build_evidence(docs, groups, now, settings)
    await session.execute(delete(OwnershipEvidence))
    if rows:
        await session.execute(insert(OwnershipEvidence), [asdict(row) for row in rows])
    return len(rows)


class PgOwnershipGraph:
    def __init__(self, session: AsyncSession, settings: OwnershipSettings) -> None:
        self.session = session
        self.settings = settings

    async def resolve(self, text: str) -> str | None:
        """The known entity that ``text`` names: an exact name ("billing",
        "foo/billing"), else the longest entity mentioned in it."""
        known = list(await self.session.scalars(select(OwnershipEvidence.entity).distinct()))
        name = text.strip().lower().split("/")[-1]
        if name in known:
            return name
        found = [entity for entity in known if mentions(entity, text)]
        return max(found, key=len) if found else None

    async def evidence_doc_ids(self, entity: str) -> list[str]:
        """Documents with code, README or catalog evidence about ``entity``."""
        found = await self.session.scalars(
            select(OwnershipEvidence.doc_id)
            .distinct()
            .where(
                OwnershipEvidence.entity == entity,
                OwnershipEvidence.kind.in_(("codeowners", "readme", "catalog")),
            )
        )
        return list(found)

    async def who_owns(self, entity: str, *, ctx: CallContext) -> list[OwnerClaim]:
        """Claims, best first: every team claim, then at most ``max_person_claims`` people
        who work on the entity (from ticket assignment)."""
        with tracing.span("find-owners", as_type="retriever", input={"entity": entity}) as span:
            claims = await self._claims(entity, ctx)
            span.update(output=[tracing.claim_view(claim) for claim in claims])
        return claims

    async def _claims(self, entity: str, ctx: CallContext) -> list[OwnerClaim]:
        resolved = await self.resolve(entity)
        if resolved is None:
            return []
        query = select(*EVIDENCE_COLUMNS).where(OwnershipEvidence.entity == resolved)
        if not ctx.is_scheduled:
            principals = sorted(await principals_of(self.session, ctx.username))
            query = query.where(OwnershipEvidence.visibility.overlap(principals))
        by_who: dict[str, list[EvidenceRow]] = {}
        for found in await self.session.execute(query.order_by(OwnershipEvidence.weight.desc())):
            row = EvidenceRow(**found._asdict())
            by_who.setdefault(row.who, []).append(row)
        channels = set(await self.session.scalars(select(Group.name).where(Group.source == "mattermost")))
        # A claim resting only on stale evidence never ranks above a current one (D-49).
        claims = sorted(
            (_claim(resolved, who, rows, channels, self.settings) for who, rows in by_who.items()),
            key=lambda claim: (not claim.stale, claim.confidence),
            reverse=True,
        )
        teams = [claim for claim in claims if any(item.kind != "assignee" for item in claim.evidence)]
        people = [claim for claim in claims if all(item.kind == "assignee" for item in claim.evidence)]
        return teams + people[: self.settings.max_person_claims]


def _claim(
    entity: str, who: str, rows: list[EvidenceRow], channels: set[str], settings: OwnershipSettings
) -> OwnerClaim:
    support = [row for row in rows if not row.disputes]
    confidence = 1 - prod(1 - row.weight for row in support)
    stale = all(row.stale for row in support)
    if stale:
        confidence *= settings.stale_factor
    if any(row.disputes for row in rows):
        confidence *= settings.disputed_factor
    return OwnerClaim(
        entity=entity,
        who=who,
        evidence=tuple(
            Evidence(
                kind=row.kind,
                url=row.url,
                detail=row.detail,
                visibility=frozenset(row.visibility),
                stale=row.stale or row.disputes,
            )
            for row in rows
        ),
        confidence=round(confidence, settings.confidence_digits),
        channel=who if who in channels else None,
        stale=stale,
    )
