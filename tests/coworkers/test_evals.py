"""The eval checks themselves, against small fakes (the real runs need the index)."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from evals.runner import Backends, Case, Live, check_agent, check_conflict, check_ownership
from foo_coworkers.contracts import (
    PUBLIC,
    CallContext,
    Conflict,
    Evidence,
    OwnerClaim,
    Scope,
    SearchHit,
    Visibility,
)
from tests.coworkers.conftest import FakeSpan


def hit(url: str) -> SearchHit:
    return SearchHit(
        doc_id=url,
        source="bookstack",
        container="engineering-handbook",
        url=url,
        title=url,
        snippet="",
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
        owner=None,
        visibility=frozenset({PUBLIC}),
        score=1.0,
    )


def claim(who: str, *, stale: bool = False) -> OwnerClaim:
    evidence = Evidence(kind="catalog", url="http://wiki/catalog", detail="", visibility=frozenset({PUBLIC}))
    return OwnerClaim(entity="billing", who=who, evidence=(evidence,), confidence=0.5, stale=stale)


class FakeIndex:
    def __init__(self, conflicts: list[Conflict]) -> None:
        self._conflicts = conflicts

    async def search(self, query: str, *, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        return []

    async def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        return self._conflicts

    async def stale(self, *, ctx: CallContext, scope: Scope) -> list[SearchHit]:
        return []

    async def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        raise KeyError(doc_id)


class FakeGraph:
    def __init__(self, claims: list[OwnerClaim]) -> None:
        self.claims = claims
        self.asked_as: list[str] = []

    async def who_owns(self, entity: str, *, ctx: CallContext) -> list[OwnerClaim]:
        self.asked_as.append(ctx.username)
        return self.claims


class FakeAccess:
    async def readers(self, ctx: CallContext) -> set[str]:
        return {ctx.username}

    async def all_can_read(self, readers: set[str], visibility: Visibility) -> bool:
        return True


def backends(*, conflicts: Sequence[Conflict] = (), claims: Sequence[OwnerClaim] = ()) -> Backends:
    return Backends(index=FakeIndex(list(conflicts)), ownership=FakeGraph(list(claims)), access=FakeAccess())


WIKI = "http://localhost:6875/books/engineering-handbook/page/runbook-identity"
REPO = "http://localhost:3000/foo/identity/src/branch/main/docs/credentials.md"
CONFLICT_CASE: Case = {"id": "c", "kind": "conflict", "coworker": "runbook-flagger", "user": "lee.kowalski"}


def conflict(*urls: str) -> Conflict:
    return Conflict(topic="runbook identity", hits=tuple(hit(url) for url in urls), summary="")


async def test_conflict_must_name_every_expected_url_in_one_conflict() -> None:
    case = {
        **CONFLICT_CASE,
        "topic": "t",
        "expect_conflict_urls": ["/page/runbook-identity", "/foo/identity/"],
    }
    assert (await check_conflict(case, backends(conflicts=[conflict(WIKI, REPO)])))[0]
    # Split over two conflicts, or only the wiki side: not the wiki-vs-repo conflict.
    assert not (await check_conflict(case, backends(conflicts=[conflict(WIKI), conflict(REPO)])))[0]
    assert not (await check_conflict(case, backends(conflicts=[conflict(WIKI)])))[0]
    assert not (await check_conflict(case, backends(conflicts=[])))[0]


async def test_conflict_forbid_url_fails_on_a_leak_and_allows_no_conflicts() -> None:
    case = {**CONFLICT_CASE, "topic": "t", "forbid_url": ["localhost:3000"]}
    assert (await check_conflict(case, backends(conflicts=[conflict(WIKI)])))[0]
    assert (await check_conflict(case, backends(conflicts=[])))[0]
    assert not (await check_conflict(case, backends(conflicts=[conflict(WIKI, REPO)])))[0]


async def test_ownership_without_expect_owner_rejects_a_stale_best_claim() -> None:
    case = {"id": "o", "entity": "billing", "user": "ada.ali", "stale_owner": "team-atlas"}
    fake = backends(claims=[claim("team-atlas", stale=True), claim("omar.nguyen")])
    assert not (await check_ownership(case, fake))[0]
    assert isinstance(fake.ownership, FakeGraph) and fake.ownership.asked_as == ["ada.ali"]
    assert not (await check_ownership(case, backends(claims=[claim("team-x", stale=True)])))[0]
    assert (await check_ownership(case, backends(claims=[claim("team-eng-billing"), claim("team-atlas")])))[0]
    assert (await check_ownership(case, backends(claims=[])))[0]


async def test_ownership_default_requester_is_lee() -> None:
    fake = backends(claims=[claim("team-eng-billing")])
    assert (
        await check_ownership({"id": "o", "entity": "billing", "expect_owner": "team-eng-billing"}, fake)
    )[0]
    assert isinstance(fake.ownership, FakeGraph) and fake.ownership.asked_as == ["lee.kowalski"]


AGENT_CASE: Case = {
    "id": "a",
    "coworker": "policy-helper",
    "user": "ada.ali",
    "question": "q?",
    "must_include": ["20 weeks"],
    "rubric": "says 20 weeks",
}


def live(reply: str, verdict: bool) -> Live:
    async def ask(user: str, coworker: str, question: str) -> str:
        return reply

    async def judge(question: str, answer: str, rubric: str) -> tuple[bool, str]:
        assert (question, answer, rubric) == ("q?", reply, "says 20 weeks")
        return verdict, "because"

    return Live(ask=ask, judge=judge)


async def test_agent_case_needs_both_the_checks_and_the_judge(
    spans: list[tuple[str, dict[str, Any], FakeSpan]],
) -> None:
    assert (await check_agent(AGENT_CASE, live("It is 20 weeks.", True)))[0] is True
    assert (await check_agent(AGENT_CASE, live("It is 20 weeks.", False)))[0] is False
    assert (await check_agent(AGENT_CASE, live("It is 16 weeks.", True)))[0] is False
    name, _, span = spans[0]
    assert name == "judge:a"
    assert span.scores == [{"name": "judge", "value": 1.0, "comment": "because"}]


async def test_curly_apostrophes_match_plain_ones(spans: list[tuple[str, dict[str, Any], FakeSpan]]) -> None:
    case = {**AGENT_CASE, "must_include": [], "must_include_any": ["can't", "couldn't"]}
    assert (await check_agent(case, live("I couldn’t find that.", True)))[0] is True


async def test_channel_cases_are_skipped_without_asking(
    spans: list[tuple[str, dict[str, Any], FakeSpan]],
) -> None:
    async def never(user: str, coworker: str, question: str) -> str:
        raise AssertionError("must not ask")

    async def passes(question: str, answer: str, rubric: str) -> tuple[bool, str]:
        return True, ""

    passed, _ = await check_agent({**AGENT_CASE, "where": "channel"}, Live(ask=never, judge=passes))
    assert passed is None
    assert spans == []
