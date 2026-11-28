"""Round 2 fixes against the real crawl: near-duplicates don't bury the canonical page
(D-46), wiki runbooks are compared with their repo (D-47), and people who can't read
the code don't get a dissolved team as the owner (D-48, D-49)."""

from __future__ import annotations

import pytest

from foo_coworkers.contracts import CallContext
from foo_coworkers.knowledge import Knowledge
from tests.knowledge.conftest import ALL, dm

LEE, ADA = dm("lee.kowalski"), dm("ada.ali")
SAAS_PAGE = "/books/it/page/buying-a-new-saas-tool"


@pytest.mark.parametrize("ctx", [LEE, ADA], ids=["lee", "ada"])
async def test_the_canonical_saas_page_is_not_buried_by_near_duplicates(
    crawled: Knowledge, ctx: CallContext
) -> None:
    hits = await crawled.index.search("who approves new SaaS tools", ctx=ctx, scope=ALL, limit=8)
    assert len(hits) == 8
    assert any(hit.url.endswith(SAAS_PAGE) for hit in hits)
    tickets = [hit for hit in hits if "SaaS review: new tool for" in hit.title]
    questions = [
        hit for hit in hits if hit.title.endswith("Who approves new SaaS tools? My team wants to trial one")
    ]
    assert 1 <= len(tickets) <= 2 and 1 <= len(questions) <= 2


@pytest.mark.parametrize("service", ["sessions", "identity"])
async def test_the_wiki_runbook_disagrees_with_the_repo(crawled: Knowledge, service: str) -> None:
    conflicts = await crawled.index.conflicts(f"runbook {service}", ctx=LEE, scope=ALL)
    conflict = next(
        conflict for conflict in conflicts if conflict.summary.startswith(f'Wiki "Runbook: {service}"')
    )
    assert f'old password manager vault "{service}-prod"' in conflict.summary
    assert "IT Helpdesk project" in conflict.summary and "last reviewed 2024" in conflict.summary
    assert {hit.title for hit in conflict.hits} == {
        f"Runbook: {service}",
        f"foo/{service}: docs/credentials.md",
    }
    wiki = next(hit for hit in conflict.hits if hit.source == "bookstack")
    assert wiki.conflicts_with == (f"gitea:file:foo/{service}:docs/credentials.md",)


@pytest.mark.parametrize("service", ["sessions", "identity"])
async def test_someone_without_repo_access_sees_no_repo_side(crawled: Knowledge, service: str) -> None:
    conflicts = await crawled.index.conflicts(f"runbook {service}", ctx=ADA, scope=ALL)
    assert any(
        hit.title == f"Runbook: {service}" for conflict in conflicts for hit in conflict.hits
    )  # the chat dispute
    assert not [conflict for conflict in conflicts if conflict.summary.startswith("Wiki ")]
    assert not [hit for conflict in conflicts for hit in conflict.hits if hit.source == "gitea"]
    assert not [conflict for conflict in conflicts if "IT Helpdesk" in conflict.summary]


async def test_a_current_runbook_has_no_repo_conflict(crawled: Knowledge) -> None:
    conflicts = await crawled.index.conflicts("runbook checkout", ctx=LEE, scope=ALL)
    assert not [conflict for conflict in conflicts if conflict.summary.startswith("Wiki ")]


async def test_without_gitea_the_team_channel_beats_the_dissolved_team(crawled: Knowledge) -> None:
    claims = await crawled.graph.who_owns("billing", ctx=ADA)
    best = claims[0]
    assert best.who == "team-eng-billing" and not best.stale and best.channel == "team-eng-billing"
    assert [item.url for item in best.evidence] == ["http://localhost:8065/foo/channels/team-eng-billing"]
    atlas = next(claim for claim in claims if claim.who == "team-atlas")
    assert atlas.stale and claims.index(atlas) > 0 and atlas.confidence < best.confidence


async def test_a_stale_claim_never_ranks_above_a_current_one(crawled: Knowledge) -> None:
    for entity in ("billing", "webhooks", "recommendations", "perf-engineering"):
        for ctx in (LEE, ADA):
            teams = [
                claim
                for claim in await crawled.graph.who_owns(entity, ctx=ctx)
                if any(item.kind != "assignee" for item in claim.evidence)
            ]
            flags = [claim.stale for claim in teams]
            assert flags == sorted(flags), (
                entity,
                ctx.username,
                [(claim.who, claim.stale) for claim in teams],
            )
            assert not teams[0].stale
