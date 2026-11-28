"""Ownership graph (D-13): who owns a service, weighted by evidence.

Evidence is rebuilt from the indexed documents after every crawl:

- CODEOWNERS (weight 0.9): the current truth; ``# was: @org/team (team dissolved)``
  comments mark dissolved teams;
- the repo README's "Owned by **team**" line (0.6);
- the Service Catalog wiki table (0.4);
- Redmine assignees of issues that name the service (0.15 each: a person who works
  on it, not an owning team);
- chat threads that mention the service, an ownership word and a claimed owner
  (0.2), or that dispute that owner ("I don't think that team exists anymore");
- the team channel ``team-eng-<service>`` (chat, 0.2): weak, but people without a
  Gitea account can see it, so they don't end up with only the stale catalog (D-48).

Weights halve every two years of age. README and catalog evidence is stale when it
names a team that no longer exists (no Gitea team or channel of that name) or when
CODEOWNERS says otherwise (the D-13 order: CODEOWNERS > README > catalog); a claim
resting only on
stale evidence is stale. Evidence keeps its document's visibility, so a requester
only sees claims backed by what they can read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from math import prod
from typing import Any, Literal

from foo_coworkers.contracts import CallContext, Evidence, OwnerClaim
from foo_coworkers.knowledge.access import principals_of
from foo_coworkers.knowledge.store import Conn

Kind = Literal["codeowners", "catalog", "readme", "assignee", "chat"]
WEIGHTS: dict[Kind, float] = {"codeowners": 0.9, "readme": 0.6, "catalog": 0.4, "assignee": 0.15, "chat": 0.2}
OWNED_BY = re.compile(r"owned by\s+\**@?([\w./-]+?)\**[\s.]", re.IGNORECASE)
HALF_LIFE_DAYS = 730
MAX_PERSON_CLAIMS = 3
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
    kind: Kind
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
    d: DocRow, entity: str, who: str, kind: Kind, detail: str, now: datetime, disputes: bool = False
) -> Row:
    weight = WEIGHTS[kind] * 0.5 ** ((now - d.updated_at).days / HALF_LIFE_DAYS)
    return Row(entity, who, kind, d.url, detail, weight, False, disputes, d.visibility, d.doc_id)


def build_evidence(docs: list[DocRow], groups: set[str], now: datetime) -> list[Row]:
    rows: list[Row] = []
    dissolved: set[str] = set()  # teams a CODEOWNERS comment says were dissolved
    for d in docs:
        if d.doc_id.startswith("gitea:file:") and d.title.endswith(": CODEOWNERS"):
            owners, gone = codeowners(d.body)
            dissolved.update(gone)
            entity = d.container.split("/")[-1]
            rows += [
                _row(d, entity, w, "codeowners", f"CODEOWNERS of {d.container}: @{w}", now) for w in owners
            ]
        elif d.doc_id.startswith("gitea:file:") and d.title.endswith(": README.md"):
            entity = d.container.split("/")[-1]
            for who in OWNED_BY.findall(d.body):
                rows.append(_row(d, entity, who, "readme", f"README of {d.container}: owned by {who}", now))
        elif d.source == "bookstack":
            note = f" ({d.stale_reason})" if d.stale_reason else ""
            for service, who in catalog_rows(d.body):
                rows.append(
                    _row(d, service, who, "catalog", f"{d.title}{note}: {service} owned by {who}", now)
                )
    claimed: dict[str, set[str]] = {}
    for r in rows:
        claimed.setdefault(r.entity, set()).add(r.who)
    rows += team_channel_rows(docs, claimed, now)
    for d in docs:
        if d.source == "redmine" and d.owner:
            for entity in sorted(e for e in claimed if mentions(e, d.title)):
                rows.append(_row(d, entity, d.owner, "assignee", f"assigned {d.title}", now))
        elif d.source == "mattermost" and OWNERSHIP_WORD.search(d.body):
            disputes = DOUBT.search(d.body) is not None
            detail = f"chat {'disputes' if disputes else 'says'}: {d.body.splitlines()[0][:160]}"
            for entity in sorted(e for e in claimed if mentions(e, d.body)):
                for who in sorted(w for w in claimed[entity] if mentions(w, d.body)):
                    rows.append(_row(d, entity, who, "chat", detail, now, disputes))
    current: dict[str, set[str]] = {}
    for r in rows:
        if r.kind == "codeowners":
            current.setdefault(r.entity, set()).add(r.who)
    return [_mark_stale(r, current.get(r.entity, set()), groups, dissolved) for r in rows]


def team_channel_rows(docs: list[DocRow], claimed: dict[str, set[str]], now: datetime) -> list[Row]:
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
        rows.append(replace(_row(d, entity, team, "chat", detail, now), url=url))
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


def rebuild(conn: Conn, now: datetime) -> int:
    docs = [DocRow(*r) for r in conn.execute(f"select {DOC_COLUMNS} from knowledge.documents")]
    groups = {r[0] for r in conn.execute("select name from knowledge.groups")}
    rows = build_evidence(docs, groups, now)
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
    def __init__(self, conn: Conn) -> None:
        self.conn = conn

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
            (_claim(resolved, who, rows, channels) for who, rows in by_who.items()),
            key=lambda c: (not c.stale, c.confidence),
            reverse=True,
        )
        teams = [c for c in claims if any(e.kind != "assignee" for e in c.evidence)]
        people = [c for c in claims if all(e.kind == "assignee" for e in c.evidence)]
        return teams + people[:MAX_PERSON_CLAIMS]


def _claim(entity: str, who: str, rows: list[Any], channels: set[str]) -> OwnerClaim:
    support = [r for r in rows if not r[6]]
    confidence = 1 - prod(1 - r[4] for r in support)
    stale = all(r[5] for r in support)
    if stale:
        confidence *= 0.5
    if any(r[6] for r in rows):
        confidence *= 0.5
    return OwnerClaim(
        entity=entity,
        who=who,
        evidence=tuple(
            Evidence(kind=r[1], url=r[2], detail=r[3], visibility=frozenset(r[7]), stale=r[5] or r[6])
            for r in rows
        ),
        confidence=round(confidence, 3),
        channel=who if who in channels else None,
        stale=stale,
    )
