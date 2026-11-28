"""Permissions (D-04, D-07, D-12, D-18): lee.kowalski (Engineering) and ada.ali
(Sales) never see each other's restricted content, the index's ACLs agree with the
source systems, and the audience checks work."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

import pytest

from foo_coworkers.contracts import CallContext, Source
from foo_coworkers.db import fetch_rows, fetch_value, fetch_values
from foo_coworkers.knowledge import Knowledge
from foo_coworkers.knowledge.access import principals_of
from tests.knowledge.conftest import ALL, dm

LEE, ADA = "lee.kowalski", "ada.ali"


@dataclass(frozen=True)
class Located:
    doc_id: str
    source: str
    container: str


@dataclass(frozen=True)
class Membership:
    username: str
    doc_id: str


def _visible(knowledge: Knowledge, username: str) -> dict[str, Located]:
    docs = fetch_rows(
        knowledge.conn,
        Located,
        "select doc_id, source, container from knowledge.documents where visibility && %s::text[]",
        (sorted(principals_of(knowledge.conn, username)),),
    )
    return {doc.doc_id: doc for doc in docs}


def _member_of_private_channel(knowledge: Knowledge) -> tuple[str, str]:
    """(username, doc_id) of a thread in a private channel and one of its members."""
    rows = fetch_rows(
        knowledge.conn,
        Membership,
        "select m.username, d.doc_id from knowledge.documents d"
        " join knowledge.memberships m on m.principal = d.visibility[1]"
        " where d.container = 'team-legal-ip' and m.username <> 'admin' limit 1",
    )
    assert rows
    return rows[0].username, rows[0].doc_id


def test_neither_sees_the_others_restricted_content(crawled: Knowledge) -> None:
    lee, ada = _visible(crawled, LEE), _visible(crawled, ADA)
    lee_only = [lee[doc_id] for doc_id in lee.keys() - ada.keys()]
    ada_only = [ada[doc_id] for doc_id in ada.keys() - lee.keys()]
    # Lee's extra content is exactly engineering's: Gitea repos and the private Redmine project.
    assert lee_only and all(
        doc.source == "gitea" or (doc.source, doc.container) == ("redmine", "eng") for doc in lee_only
    )
    # Ada (Sales) holds nothing that Lee can't see: Sales has no private project or channel.
    assert ada_only == []
    assert not [doc for doc in ada.values() if doc.source == "gitea" or doc.container == "eng"]
    assert not [doc for doc in [*lee.values(), *ada.values()] if doc.container.startswith("team-legal-")]


def test_search_and_get_document_respect_acls(crawled: Knowledge) -> None:
    query = "flaky integration test infra-storage"
    lee_hits = crawled.index.search(query, ctx=dm(LEE), scope=ALL, limit=8)
    ada_hits = crawled.index.search(query, ctx=dm(ADA), scope=ALL, limit=8)
    assert any(hit.source == "redmine" and hit.container == "eng" for hit in lee_hits)
    assert not [hit for hit in ada_hits if hit.source == "gitea" or hit.container == "eng"]
    eng_issue = next(hit.doc_id for hit in lee_hits if hit.container == "eng")
    assert crawled.index.get_document(eng_issue, ctx=dm(LEE), scope=ALL).doc_id == eng_issue
    with pytest.raises(KeyError):
        crawled.index.get_document(eng_issue, ctx=dm(ADA), scope=ALL)
    with pytest.raises(KeyError):
        crawled.index.get_document("gitea:file:foo/billing:CODEOWNERS", ctx=dm(ADA), scope=ALL)


def test_private_channel_threads_only_for_members(crawled: Knowledge) -> None:
    member, doc_id = _member_of_private_channel(crawled)
    assert crawled.index.get_document(doc_id, ctx=dm(member), scope=ALL).container == "team-legal-ip"
    for outsider in (LEE, ADA):
        with pytest.raises(KeyError):
            crawled.index.get_document(doc_id, ctx=dm(outsider), scope=ALL)


def test_ownership_evidence_follows_acls(crawled: Knowledge) -> None:
    ada_claims = crawled.graph.who_owns("billing", ctx=dm(ADA))
    evidence = [item for claim in ada_claims for item in claim.evidence]
    assert "codeowners" not in {item.kind for item in evidence}  # ada has no Gitea account
    assert all(item.visibility & principals_of(crawled.conn, ADA) for item in evidence)
    # Ada's only evidence for the real team is its public channel (D-48), never the repo.
    current = next(claim for claim in ada_claims if claim.who == "team-eng-billing")
    assert {item.kind for item in current.evidence} == {"chat"}
    assert not any("localhost:3000" in item.url for item in evidence)


def test_index_acls_agree_with_the_sources(crawled: Knowledge) -> None:
    """The live check (D-07) and the mirrored ACLs give the same answer."""
    member, private_thread = _member_of_private_channel(crawled)
    samples = [
        doc_id
        for kind in ("redmine:issue:", "gitea:file:", "gitea:pull:", "bookstack:page:", "mattermost:thread:")
        for doc_id in fetch_values(
            crawled.conn,
            "select doc_id from knowledge.documents where doc_id like %s order by doc_id limit 3",
            (kind + "%",),
        )
    ] + [private_thread]
    for username in (LEE, ADA, member):
        visible = _visible(crawled, username)
        for doc_id in samples:
            connector = crawled.index.connectors[cast(Source, doc_id.split(":")[0])]
            expected = "ok" if doc_id in visible else "denied"
            assert connector.check(doc_id, username) == expected, (username, doc_id)


def test_missing_items_leave_the_index(crawled: Knowledge) -> None:
    crawled.conn.execute(
        "insert into knowledge.documents"
        " (doc_id, source, container, url, title, body, updated_at, visibility)"
        " values ('redmine:issue:999999', 'redmine', 'it', 'http://x', 'gone', 'gone', now(), '{public}')"
    )
    with pytest.raises(KeyError):
        crawled.index.get_document("redmine:issue:999999", ctx=dm(LEE), scope=ALL)
    gone = fetch_value(
        crawled.conn, "select 1 from knowledge.documents where doc_id = 'redmine:issue:999999'"
    )
    assert gone is None


def test_audience(crawled: Knowledge) -> None:
    access = crawled.access
    eng = frozenset({"redmine:project:eng"})
    assert access.all_can_read({LEE}, eng)
    assert not access.all_can_read({LEE, ADA}, eng)
    team = fetch_value(
        crawled.conn, "select visibility from knowledge.documents where container = 'announcements' limit 1"
    )
    assert team is not None
    assert access.all_can_read({LEE, ADA}, frozenset(team))
    assert access.all_can_read({LEE}, frozenset({f"user:{LEE}"}))
    assert access.readers(dm(LEE)) == {LEE}
    foo_team = team[0].removeprefix("mm:team:")
    public = CallContext("u", LEE, "c", "O", foo_team, "b")
    readers = access.readers(public)
    assert {LEE, ADA} <= readers and len(readers) > 3000
    assert not access.all_can_read(readers, eng)  # a public channel can't see engineering tickets
