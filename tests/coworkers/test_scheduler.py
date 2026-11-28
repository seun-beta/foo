from datetime import UTC, datetime
from typing import Any

import pytest

from foo_coworkers.contracts import (
    PUBLIC,
    CallContext,
    Conflict,
    CoworkerConfig,
    Scope,
    SearchHit,
    Visibility,
)
from foo_coworkers.coworkers import templates
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.coworkers.scheduler import run_key, run_scheduled, stale_report
from foo_coworkers.db import Sessions
from foo_coworkers.settings import get_settings

NOW = datetime(2026, 11, 28, 12, tzinfo=UTC)
CHANNEL = {"id": "c1", "type": "O", "team_id": "t1"}
TEMPLATES = get_settings().coworkers.templates_dir
FLAGGER = templates.load(TEMPLATES / "runbook-flagger.yaml")


def hit(slug: str, *, stale: bool, updated: str, visibility: Visibility = frozenset({PUBLIC})) -> SearchHit:
    return SearchHit(
        doc_id=slug,
        source="bookstack",
        container="engineering-handbook",
        url=f"http://wiki/{slug}",
        title=f"Runbook: {slug}",
        snippet="",
        updated_at=datetime.fromisoformat(updated).replace(tzinfo=UTC),
        owner="team-eng-x",
        visibility=visibility,
        score=1.0,
        stale=stale,
        stale_reason="points at dc1" if stale else None,
    )


HITS = [
    hit("checkout", stale=False, updated="2026-08-24"),
    hit("sessions", stale=True, updated="2025-04-24"),
    hit("identity", stale=True, updated="2024-08-19"),
    hit("secret", stale=True, updated="2024-01-01", visibility=frozenset({"mm:channel:private"})),
]


class FakeIndex:
    def __init__(self) -> None:
        self.calls: list[tuple[CallContext, Scope]] = []

    async def search(self, query: str, *, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        raise AssertionError("the scheduler lists stale items, it doesn't search")

    async def stale(self, *, ctx: CallContext, scope: Scope) -> list[SearchHit]:
        self.calls.append((ctx, scope))
        return [hit for hit in HITS if hit.stale]

    async def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        return []

    async def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        raise KeyError(doc_id)


class FakeAccess:
    async def readers(self, ctx: CallContext) -> set[str]:
        return {"everyone-in-c1"}

    async def all_can_read(self, readers: set[str], visibility: Visibility) -> bool:
        return PUBLIC in visibility


class FakePoster:
    def __init__(self) -> None:
        self.posts: list[dict[str, str]] = []

    async def __call__(self, *, bot_user_id: str, team_id: str, channel_id: str, message: str) -> str:
        self.posts.append({"bot": bot_user_id, "team": team_id, "channel": channel_id, "message": message})
        return f"p{len(self.posts)}"


def test_run_key_changes_once_per_period() -> None:
    assert FLAGGER.schedule is not None
    week = FLAGGER.schedule
    assert run_key(week, NOW) == run_key(week, datetime(2026, 11, 28, 23, tzinfo=UTC))
    assert run_key(week, NOW) != run_key(week, datetime(2026, 12, 10, tzinfo=UTC))


def test_stale_report_lists_only_stale_oldest_first() -> None:
    report = stale_report(HITS[:3], display_name="Runbook Flagger")
    assert "2 runbook(s) look stale" in report
    assert "checkout" not in report
    assert report.index("identity") < report.index("sessions")


def test_stale_report_when_nothing_is_stale() -> None:
    assert "No stale runbooks" in stale_report(HITS[:1], display_name="R")


@pytest.fixture
async def registry(sessions: Sessions) -> DbCoworkerRegistry:
    registry = DbCoworkerRegistry(sessions)
    await registry.upsert(
        CoworkerConfig("runbook-flagger", "bot-f", "marco.jansen", FLAGGER.scope), agent_id="a1"
    )
    return registry


async def run(registry: DbCoworkerRegistry, index: FakeIndex, poster: FakePoster) -> str | None:
    return await run_scheduled(
        FLAGGER, index=index, access=FakeAccess(), registry=registry, channel=CHANNEL, post=poster, now=NOW
    )


async def test_scheduled_run_posts_as_the_bot_with_a_scheduled_context(
    registry: DbCoworkerRegistry, spans: list[tuple[str, dict[str, Any], Any]]
) -> None:
    index, poster = FakeIndex(), FakePoster()
    assert await run(registry, index, poster) == "p1"
    ctx, scope = index.calls[0]
    assert ctx.is_scheduled and ctx.bot_user_id == "bot-f" and ctx.channel_id == "c1"
    assert scope == FLAGGER.scope
    assert poster.posts[0]["bot"] == "bot-f" and poster.posts[0]["team"] == "t1"
    assert spans[0][0] == "scheduled:runbook-flagger"


async def test_audience_rule_drops_what_the_channel_cannot_see(
    registry: DbCoworkerRegistry, spans: list[tuple[str, dict[str, Any], Any]]
) -> None:
    poster = FakePoster()
    await run(registry, FakeIndex(), poster)
    message = poster.posts[0]["message"]
    assert "identity" in message and "secret" not in message


async def test_the_same_period_is_posted_once(
    registry: DbCoworkerRegistry, spans: list[tuple[str, dict[str, Any], Any]]
) -> None:
    poster = FakePoster()
    assert await run(registry, FakeIndex(), poster) == "p1"
    assert await run(registry, FakeIndex(), poster) is None
    assert len(poster.posts) == 1
