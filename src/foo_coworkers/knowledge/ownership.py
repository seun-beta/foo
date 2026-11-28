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
from dataclasses import dataclass, replace
from datetime import datetime
from math import prod
from typing import Any

from foo_coworkers.contracts import CallContext, Evidence, EvidenceKind, OwnerClaim
from foo_coworkers.knowledge.access import principals_of
from foo_coworkers.knowledge.store import Conn
from foo_coworkers.settings import OwnershipSettings

OWNED_BY = re.compile(r"owned by\s+\**@?([\w./-]+?)\**[\s.]", re.IGNORECASE)
DISSOLVED = re.compile(r"@[\w-]+/([\w-]+)\s*\((?:team )?dissolved\)", re.IGNORECASE)
OWNERSHIP_WORD = re.compile(r"\bown(?:s|er|ed|ership)?\b", re.IGNORECASE)
DOUBT = re.compile(
    r"don't think|doesn't exist|does not exist|anymore|out of date|says something else|dissolved|no longer",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Row:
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


@dataclass(frozen=True)
class DocRow:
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


DOC_COLUMNS = "doc_id, source, container, url, title, body, updated_at, owner, visibility, stale_reason"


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
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not columns:
            columns = [c.lower() for c in cells]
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
) -> Row:
    weight = settings.weights[kind] * 0.5 ** ((now - doc.updated_at).days / settings.half_life_days)
    return Row(entity, who, kind, doc.url, detail, weight, False, disputes, doc.visibility, doc.doc_id)


def is_codeowners(doc: DocRow) -> bool:
    return doc.doc_id.startswith("gitea:file:") and doc.title.endswith(": CODEOWNERS")


def codeowners_evidence(doc: DocRow, now: datetime, settings: OwnershipSettings) -> list[Row]:
    """CODEOWNERS: every owner its rules name owns the repo's service."""
    if not is_codeowners(doc):
        return []
    owners, _ = codeowners(doc.body)
    entity = doc.container.split("/")[-1]
    return [
        _row(doc, entity, owner, "codeowners", f"CODEOWNERS of {doc.container}: @{owner}", now, settings)
        for owner in owners
    ]


def readme_evidence(doc: DocRow, now: datetime, settings: OwnershipSettings) -> list[Row]:
    """The repo README's "Owned by **team**" lines."""
    if not (doc.doc_id.startswith("gitea:file:") and doc.title.endswith(": README.md")):
        return []
    entity = doc.container.split("/")[-1]
    return [
        _row(doc, entity, who, "readme", f"README of {doc.container}: owned by {who}", now, settings)
        for who in OWNED_BY.findall(doc.body)
    ]


def catalog_evidence(doc: DocRow, now: datetime, settings: OwnershipSettings) -> list[Row]:
    """Wiki tables with Service and Owner columns (the Service Catalog)."""
    if doc.source != "bookstack":
        return []
    note = f" ({doc.stale_reason})" if doc.stale_reason else ""
    return [
        _row(doc, service, who, "catalog", f"{doc.title}{note}: {service} owned by {who}", now, settings)
        for service, who in catalog_rows(doc.body)
    ]


def assignee_evidence(
    doc: DocRow, claimed: dict[str, set[str]], now: datetime, settings: OwnershipSettings
) -> list[Row]:
    """The assignee of a Redmine issue whose title names a claimed service."""
    if not (doc.source == "redmine" and doc.owner):
        return []
    return [
        _row(doc, entity, doc.owner, "assignee", f"assigned {doc.title}", now, settings)
        for entity in sorted(entity for entity in claimed if mentions(entity, doc.title))
    ]


def chat_evidence(
    doc: DocRow, claimed: dict[str, set[str]], now: datetime, settings: OwnershipSettings
) -> list[Row]:
    """A chat thread with an ownership word that names a claimed service and one of its
    claimed owners; it disputes that owner when it sounds doubtful."""
    if not (doc.source == "mattermost" and OWNERSHIP_WORD.search(doc.body)):
        return []
    disputes = DOUBT.search(doc.body) is not None
    first_line = doc.body.splitlines()[0][: settings.chat_detail_chars]
    detail = f"chat {'disputes' if disputes else 'says'}: {first_line}"
    return [
        _row(doc, entity, who, "chat", detail, now, settings, disputes)
        for entity in sorted(entity for entity in claimed if mentions(entity, doc.body))
        for who in sorted(who for who in claimed[entity] if mentions(who, doc.body))
    ]


DOCUMENT_EVIDENCE: tuple[Callable[[DocRow, datetime, OwnershipSettings], list[Row]], ...] = (
    codeowners_evidence,
    readme_evidence,
    catalog_evidence,
)
"""Evidence read from one document alone."""

MENTION_EVIDENCE: tuple[
    Callable[[DocRow, dict[str, set[str]], datetime, OwnershipSettings], list[Row]], ...
] = (
    assignee_evidence,
    chat_evidence,
)
"""Evidence from documents that mention an entity (and owner) the documents above claim."""


def dissolved_teams(docs: list[DocRow]) -> set[str]:
    """Teams a CODEOWNERS comment says were dissolved."""
    return {team for doc in docs if is_codeowners(doc) for team in codeowners(doc.body)[1]}


def build_evidence(
    docs: list[DocRow], groups: set[str], now: datetime, settings: OwnershipSettings
) -> list[Row]:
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
) -> list[Row]:
    """Chat evidence that the service's team channel exists: Foo's engineering teams
    talk in ``team-eng-<service>`` (the same name as the Gitea team and CODEOWNERS).
    The evidence is the channel's newest indexed thread, so it carries that channel's
    visibility and ages with its activity; people without a Gitea account can see it
    (D-48)."""
    newest: dict[str, DocRow] = {}
    for d in docs:
        if d.source == "mattermost" and (
            d.container not in newest or d.updated_at > newest[d.container].updated_at
        ):
            newest[d.container] = d
    rows: list[Row] = []
    for entity in sorted(claimed):
        team = f"team-eng-{entity}"
        if team not in newest:
            continue
        d = newest[team]
        detail = f"team channel ~{team} exists (last active {d.updated_at:%Y-%m-%d})"
        url = d.url.split("/pl/")[0] + f"/channels/{team}"
        rows.append(replace(_row(d, entity, team, "chat", detail, now, settings), url=url))
    return rows


def _mark_stale(row: Row, current: set[str], groups: set[str], dissolved: set[str]) -> Row:
    """Flag a README or catalog entry whose team is gone or that CODEOWNERS contradicts. The
    reason names no other document's content: the requester may not be able to read
    the CODEOWNERS file."""
    if row.kind not in ("readme", "catalog"):
        return row
    reasons = []
    if row.who in dissolved:
        reasons.append(f"{row.who} was dissolved")
    elif row.who not in groups:
        reasons.append(f"no team or channel named {row.who} exists")
    if current and row.who not in current:
        reasons.append("contradicted by the repo's CODEOWNERS")
    if not reasons:
        return row
    return replace(row, detail=f"{row.detail} [stale: {'; '.join(reasons)}]", stale=True)


def rebuild(conn: Conn, now: datetime, settings: OwnershipSettings) -> int:
    docs = [DocRow(*r) for r in conn.execute(f"select {DOC_COLUMNS} from knowledge.documents")]
    groups = {r[0] for r in conn.execute("select name from knowledge.groups")}
    rows = build_evidence(docs, groups, now, settings)
    with conn.transaction():
        conn.execute("delete from knowledge.ownership_evidence")
        with conn.cursor().copy(
            "copy knowledge.ownership_evidence (entity, who, kind, url, detail, weight, stale,"
            " disputes, visibility, doc_id) from stdin"
        ) as copy:
            for r in rows:
                copy.write_row(
                    (
                        r.entity,
                        r.who,
                        r.kind,
                        r.url,
                        r.detail,
                        r.weight,
                        r.stale,
                        r.disputes,
                        r.visibility,
                        r.doc_id,
                    )
                )
    return len(rows)


class PgOwnershipGraph:
    def __init__(self, conn: Conn, settings: OwnershipSettings) -> None:
        self.conn = conn
        self.settings = settings

    def resolve(self, text: str) -> str | None:
        """The known entity that ``text`` names: an exact name ("billing",
        "foo/billing"), else the longest entity mentioned in it."""
        known = [r[0] for r in self.conn.execute("select distinct entity from knowledge.ownership_evidence")]
        name = text.strip().lower().split("/")[-1]
        if name in known:
            return name
        found = [e for e in known if mentions(e, text)]
        return max(found, key=len) if found else None

    def who_owns(self, entity: str, *, ctx: CallContext) -> list[OwnerClaim]:
        """Claims, best first: every team claim, then at most three people who work on
        the entity (from ticket assignment)."""
        resolved = self.resolve(entity)
        if resolved is None:
            return []
        sql = (
            "select who, kind, url, detail, weight, stale, disputes, visibility"
            " from knowledge.ownership_evidence where entity = %s"
        )
        params: list[Any] = [resolved]
        if not ctx.is_scheduled:
            sql += " and visibility && %s::text[]"
            params.append(sorted(principals_of(self.conn, ctx.username)))
        by_who: dict[str, list[Any]] = {}
        for row in self.conn.execute(sql + " order by weight desc", params):
            by_who.setdefault(row[0], []).append(row)
        channels = {
            r[0] for r in self.conn.execute("select name from knowledge.groups where source = 'mattermost'")
        }
        # A claim resting only on stale evidence never ranks above a current one (D-49).
        claims = sorted(
            (_claim(resolved, who, rows, channels, self.settings) for who, rows in by_who.items()),
            key=lambda c: (not c.stale, c.confidence),
            reverse=True,
        )
        teams = [c for c in claims if any(e.kind != "assignee" for e in c.evidence)]
        people = [c for c in claims if all(e.kind == "assignee" for e in c.evidence)]
        return teams + people[: self.settings.max_person_claims]


def _claim(
    entity: str, who: str, rows: list[Any], channels: set[str], settings: OwnershipSettings
) -> OwnerClaim:
    support = [r for r in rows if not r[6]]
    confidence = 1 - prod(1 - r[4] for r in support)
    stale = all(r[5] for r in support)
    if stale:
        confidence *= settings.stale_factor
    if any(r[6] for r in rows):
        confidence *= settings.disputed_factor
    return OwnerClaim(
        entity=entity,
        who=who,
        evidence=tuple(
            Evidence(kind=r[1], url=r[2], detail=r[3], visibility=frozenset(r[7]), stale=r[5] or r[6])
            for r in rows
        ),
        confidence=round(confidence, settings.confidence_digits),
        channel=who if who in channels else None,
        stale=stale,
    )
