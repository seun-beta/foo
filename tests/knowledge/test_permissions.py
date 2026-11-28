"""Permissions (D-04, D-07, D-12, D-18): lee.kowalski (Engineering) and ada.ali
(Sales) never see each other's restricted content, the index's ACLs agree with the
source systems, and the audience checks work."""

from __future__ import annotations

from typing import Any, cast

import pytest

from foo_coworkers.contracts import CallContext, Source
from foo_coworkers.knowledge import Knowledge
from foo_coworkers.knowledge.access import principals_of
from tests.knowledge.conftest import ALL, dm

LEE, ADA = "lee.kowalski", "ada.ali"


def _visible(k: Knowledge, username: str) -> dict[str, Any]:
    rows = k.conn.execute(
        "select doc_id, source, container from knowledge.documents where visibility && %s::text[]",
        (sorted(principals_of(k.conn, username)),),
    ).fetchall()
    return {r[0]: r for r in rows}


def _member_of_private_channel(k: Knowledge) -> tuple[str, str]:
    """(username, doc_id) of a thread in a private channel and one of its members."""
    row = k.conn.execute(
        "select m.username, d.doc_id from knowledge.documents d"
        " join knowledge.memberships m on m.principal = d.visibility[1]"
        " where d.container = 'team-legal-ip' and m.username <> 'admin' limit 1"
    ).fetchone()
    assert row is not None
    return row[0], row[1]


def test_neither_sees_the_others_restricted_content(crawled: Knowledge) -> None:
    lee, ada = _visible(crawled, LEE), _visible(crawled, ADA)
    lee_only = [lee[d] for d in lee.keys() - ada.keys()]
    ada_only = [ada[d] for d in ada.keys() - lee.keys()]
    # Lee's extra content is exactly engineering's: Gitea repos and the private Redmine project.
    assert lee_only and all(r[1] == "gitea" or (r[1], r[2]) == ("redmine", "eng") for r in lee_only)
    # Ada (Sales) holds nothing that Lee can't see: Sales has no private project or channel.
    assert ada_only == []
    assert not [d for d in ada.values() if d[1] == "gitea" or d[2] == "eng"]
    assert not [d for d in [*lee.values(), *ada.values()] if d[2].startswith("team-legal-")]


def test_search_and_get_document_respect_acls(crawled: Knowledge) -> None:
    query = "flaky integration test infra-storage"
    lee_hits = crawled.index.search(query, ctx=dm(LEE), scope=ALL, k=8)
    ada_hits = crawled.index.search(query, ctx=dm(ADA), scope=ALL, k=8)
    assert any(h.source == "redmine" and h.container == "eng" for h in lee_hits)
    assert not [h for h in ada_hits if h.source == "gitea" or h.container == "eng"]
    eng_issue = next(h.doc_id for h in lee_hits if h.container == "eng")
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
    kinds = {e.kind for c in ada_claims for e in c.evidence}
    assert "codeowners" not in kinds  # ada has no Gitea account
    assert all(e.visibility & principals_of(crawled.conn, ADA) for c in ada_claims for e in c.evidence)
    # Ada's only evidence for the real team is its public channel (D-48), never the repo.
    current = next(c for c in ada_claims if c.who == "team-eng-billing")
    assert {e.kind for e in current.evidence} == {"chat"}
    assert not any("localhost:3000" in e.url for c in ada_claims for e in c.evidence)


def test_index_acls_agree_with_the_sources(crawled: Knowledge) -> None:
    """The live check (D-07) and the mirrored ACLs give the same answer."""
    member, private_thread = _member_of_private_channel(crawled)
    samples = [
        r[0]
        for kind in ("redmine:issue:", "gitea:file:", "gitea:pull:", "bookstack:page:", "mattermost:thread:")
        for r in crawled.conn.execute(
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
    gone = crawled.conn.execute("select 1 from knowledge.documents where doc_id = 'redmine:issue:999999'")
    assert gone.fetchone() is None


def test_audience(crawled: Knowledge) -> None:
    access = crawled.access
    eng = frozenset({"redmine:project:eng"})
    assert access.all_can_read({LEE}, eng)
    assert not access.all_can_read({LEE, ADA}, eng)
    team = crawled.conn.execute(
        "select visibility from knowledge.documents where container = 'announcements' limit 1"
    ).fetchone()
    assert team is not None
    assert access.all_can_read({LEE, ADA}, frozenset(team[0]))
    assert access.all_can_read({LEE}, frozenset({f"user:{LEE}"}))
    assert access.readers(dm(LEE)) == {LEE}
    foo_team = team[0][0].removeprefix("mm:team:")
    public = CallContext("u", LEE, "c", "O", foo_team, "b")
    readers = access.readers(public)
    assert {LEE, ADA} <= readers and len(readers) > 3000
    assert not access.all_can_read(readers, eng)  # a public channel can't see engineering tickets
