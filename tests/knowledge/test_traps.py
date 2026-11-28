"""The planted traps (foo-data-map): stale dc1 runbooks, the outdated us-east answer
and the ownership conflicts."""

from __future__ import annotations

from foo_coworkers.knowledge import Knowledge
from tests.knowledge.conftest import ALL, dm

LEE = dm("lee.kowalski")
DC1_RUNBOOKS = {
    "identity",
    "data-platform",
    "observability",
    "sessions",
    "email-delivery",
    "fraud-signals",
    "perf-engineering",
}


def test_every_dc1_runbook_is_stale_and_no_current_one_is(crawled: Knowledge) -> None:
    rows = crawled.conn.execute(
        "select title, body, stale, stale_reason from knowledge.documents"
        " where source = 'bookstack' and title like 'Runbook: %%'"
    ).fetchall()
    stale = {r[0].removeprefix("Runbook: ") for r in rows if r[2]}
    assert stale == DC1_RUNBOOKS
    assert all("dc1" in r[1] and r[3] == "last reviewed 2024" for r in rows if r[2])
    assert all("dc1" not in r[1] for r in rows if not r[2])


def test_search_flags_the_stale_runbook_and_its_chat_disputes(crawled: Knowledge) -> None:
    hits = crawled.index.search("how do I restart the identity service", ctx=LEE, scope=ALL, k=8)
    runbook = next(h for h in hits if h.title == "Runbook: identity")
    assert runbook is hits[0]
    assert runbook.stale and runbook.stale_reason == "last reviewed 2024"
    assert runbook.conflicts_with and all(d.startswith("mattermost:thread:") for d in runbook.conflicts_with)


def test_conflicts_show_the_runbook_against_chat(crawled: Knowledge) -> None:
    conflicts = crawled.index.conflicts("runbook for observability", ctx=LEE, scope=ALL)
    conflict = next(c for c in conflicts if any(h.title == "Runbook: observability" for h in c.hits))
    assert "disputed" in conflict.summary and "last reviewed 2024" in conflict.summary
    assert {h.source for h in conflict.hits} == {"bookstack", "mattermost"}
    dates = [h.updated_at for h in conflict.hits]
    assert dates == sorted(dates, reverse=True)


def test_the_us_east_answer_is_stale_and_disputed(crawled: Knowledge) -> None:
    hits = crawled.index.search("where is customer data stored?", ctx=dm("ada.ali"), scope=ALL, k=8)
    answer = next(h for h in hits if h.title.startswith("Approved answer"))
    assert answer.stale and "two years ago" in (answer.stale_reason or "")
    assert "us-east" in answer.snippet
    conflicts = crawled.index.conflicts("where is customer data stored?", ctx=dm("ada.ali"), scope=ALL)
    conflict = next(c for c in conflicts if answer.doc_id in {h.doc_id for h in c.hits})
    assert "18 chat thread(s)" in conflict.summary


def test_codeowners_beats_the_stale_catalog(crawled: Knowledge) -> None:
    for service, current, legacy in (
        ("billing", "team-eng-billing", "team-atlas"),
        ("api-gateway", "team-eng-api-gateway", "team-atlas"),
        ("recommendations", "team-eng-recommendations", "team-platform-legacy"),
        ("ml-platform", "team-eng-ml-platform", "team-platform-legacy"),
    ):
        claims = crawled.graph.who_owns(f"who owns {service}?", ctx=LEE)
        assert claims[0].who == current and not claims[0].stale
        assert claims[0].channel == current  # route requests to the team's channel
        old = next(c for c in claims if c.who == legacy)
        assert old.stale and old.channel is None and old.confidence < claims[0].confidence
        assert {e.kind for e in old.evidence if e.stale} >= {"readme", "catalog"}


def test_an_agreed_owner_has_no_conflict(crawled: Knowledge) -> None:
    claims = crawled.graph.who_owns("checkout", ctx=LEE)
    teams = [c for c in claims if any(e.kind != "assignee" for e in c.evidence)]
    assert [c.who for c in teams] == ["team-eng-checkout"]
    assert {e.kind for e in teams[0].evidence} >= {"codeowners", "catalog"}
    assert not crawled.index._ownership_conflict("checkout", LEE, ALL)


def test_conflicts_report_the_ownership_disagreement(crawled: Knowledge) -> None:
    conflicts = crawled.index.conflicts("who owns webhooks", ctx=LEE, scope=ALL)
    conflict = next(c for c in conflicts if c.summary.startswith("Owner of webhooks"))
    assert "team-eng-webhooks" in conflict.summary and "team-atlas" in conflict.summary
    titles = {h.title for h in conflict.hits}
    assert titles == {"foo/webhooks: CODEOWNERS", "foo/webhooks: README.md", "Service Catalog"}
