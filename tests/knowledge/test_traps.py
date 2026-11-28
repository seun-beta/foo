"""The planted traps (foo-data-map): stale dc1 runbooks, the outdated us-east answer
and the ownership conflicts."""

from __future__ import annotations

from dataclasses import dataclass

from foo_coworkers.db import fetch_rows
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


@dataclass(frozen=True)
class Runbook:
    title: str
    body: str
    stale: bool
    stale_reason: str | None


def test_every_dc1_runbook_is_stale_and_no_current_one_is(crawled: Knowledge) -> None:
    runbooks = fetch_rows(
        crawled.conn,
        Runbook,
        "select title, body, stale, stale_reason from knowledge.documents"
        " where source = 'bookstack' and title like 'Runbook: %%'",
    )
    stale = {runbook.title.removeprefix("Runbook: ") for runbook in runbooks if runbook.stale}
    assert stale == DC1_RUNBOOKS
    assert all(
        "dc1" in runbook.body and runbook.stale_reason == "last reviewed 2024"
        for runbook in runbooks
        if runbook.stale
    )
    assert all("dc1" not in runbook.body for runbook in runbooks if not runbook.stale)


def test_search_flags_the_stale_runbook_and_its_chat_disputes(crawled: Knowledge) -> None:
    hits = crawled.index.search("how do I restart the identity service", ctx=LEE, scope=ALL, limit=8)
    runbook = next(hit for hit in hits if hit.title == "Runbook: identity")
    assert runbook is hits[0]
    assert runbook.stale and runbook.stale_reason == "last reviewed 2024"
    assert runbook.conflicts_with and all(
        doc_id.startswith("mattermost:thread:") for doc_id in runbook.conflicts_with
    )


def test_conflicts_show_the_runbook_against_chat(crawled: Knowledge) -> None:
    conflicts = crawled.index.conflicts("runbook for observability", ctx=LEE, scope=ALL)
    conflict = next(
        conflict
        for conflict in conflicts
        if any(hit.title == "Runbook: observability" for hit in conflict.hits)
    )
    # The newest chat thread and its date come first, then the stale page and why (D-52).
    assert conflict.summary.startswith('Chat, 2026-08-17: "nico.patel: dc1 is gone"')
    assert conflict.summary.endswith(
        'Disputed item: "Runbook: observability" (bookstack, updated 2024-10-06); stale: last reviewed 2024.'
    )
    assert {hit.source for hit in conflict.hits} == {"bookstack", "mattermost"}
    dates = [hit.updated_at for hit in conflict.hits]
    assert dates == sorted(dates, reverse=True)


def test_the_us_east_answer_is_stale_and_disputed(crawled: Knowledge) -> None:
    hits = crawled.index.search("where is customer data stored?", ctx=dm("ada.ali"), scope=ALL, limit=8)
    answer = next(hit for hit in hits if hit.title.startswith("Approved answer"))
    assert answer.stale and "two years ago" in (answer.stale_reason or "")
    assert "us-east" in answer.snippet
    conflicts = crawled.index.conflicts("where is customer data stored?", ctx=dm("ada.ali"), scope=ALL)
    conflict = next(
        conflict for conflict in conflicts if answer.doc_id in {hit.doc_id for hit in conflict.hits}
    )
    # Leads with the newest thread, quoted as chat (a question), not as an approved answer.
    assert conflict.summary.startswith(
        "Chat, 2026-09-29: \"yuki.fernandes: Is the approved answer for 'where is my data stored?'"
        " still right?"
    )
    assert "the latest of 18 chat thread(s)" in conflict.summary
    assert "not an approved answer" in conflict.summary
    assert conflict.summary.endswith(
        'Disputed item: "Approved answer: Where is customer data stored?" (bookstack, updated'
        " 2024-09-01); stale: last reviewed two years ago."
    )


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
        old = next(claim for claim in claims if claim.who == legacy)
        assert old.stale and old.channel is None and old.confidence < claims[0].confidence
        assert {item.kind for item in old.evidence if item.stale} >= {"readme", "catalog"}


def test_an_agreed_owner_has_no_conflict(crawled: Knowledge) -> None:
    claims = crawled.graph.who_owns("checkout", ctx=LEE)
    teams = [claim for claim in claims if any(item.kind != "assignee" for item in claim.evidence)]
    assert [claim.who for claim in teams] == ["team-eng-checkout"]
    assert {item.kind for item in teams[0].evidence} >= {"codeowners", "catalog"}
    assert not crawled.index._ownership_conflict("checkout", LEE, ALL)


def test_conflicts_report_the_ownership_disagreement(crawled: Knowledge) -> None:
    conflicts = crawled.index.conflicts("who owns webhooks", ctx=LEE, scope=ALL)
    conflict = next(conflict for conflict in conflicts if conflict.summary.startswith("Owner of webhooks"))
    assert "team-eng-webhooks" in conflict.summary and "team-atlas" in conflict.summary
    titles = {hit.title for hit in conflict.hits}
    assert titles == {"foo/webhooks: CODEOWNERS", "foo/webhooks: README.md", "Service Catalog"}
