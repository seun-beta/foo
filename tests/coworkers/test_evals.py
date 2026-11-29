"""The eval tasks and checks themselves, against small fakes (the real runs are Langfuse
experiments over the crawled index, D-74)."""

from collections.abc import Sequence
from datetime import UTC, datetime

from evals.runner import (
    Backends,
    Case,
    check_agent,
    check_conflict,
    check_ownership,
    evaluator,
    owner_claims,
)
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


def claim(who: str, *, stale: bool = False) -> dict[str, object]:
    """A claim as the ownership task outputs it."""
    return {"who": who, "confidence": 0.5, "stale": stale}


class FakeIndex:
    async def search(self, query: str, *, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        return []

    async def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        return []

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


def backends(claims: Sequence[OwnerClaim] = ()) -> Backends:
    return Backends(index=FakeIndex(), ownership=FakeGraph(list(claims)), access=FakeAccess())


WIKI = "http://localhost:6875/books/engineering-handbook/page/runbook-identity"
REPO = "http://localhost:3000/foo/identity/src/branch/main/docs/credentials.md"
CONFLICT_INPUT: Case = {
    "kind": "conflict",
    "coworker": "runbook-flagger",
    "user": "lee.kowalski",
    "topic": "t",
}


def conflicts(*url_sets: list[str]) -> dict[str, object]:
    """Conflicts as the conflict task outputs them: each one's hit urls."""
    return {"conflicts": list(url_sets)}


def test_conflict_must_name_every_expected_url_in_one_conflict() -> None:
    expected = {"expect_conflict_urls": ["/page/runbook-identity", "/foo/identity/"]}
    assert check_conflict(CONFLICT_INPUT, conflicts([WIKI, REPO]), expected)[0]
    # Split over two conflicts, or only the wiki side: not the wiki-vs-repo conflict.
    assert not check_conflict(CONFLICT_INPUT, conflicts([WIKI], [REPO]), expected)[0]
    assert not check_conflict(CONFLICT_INPUT, conflicts([WIKI]), expected)[0]
    assert not check_conflict(CONFLICT_INPUT, conflicts(), expected)[0]


def test_conflict_forbid_url_fails_on_a_leak_and_allows_no_conflicts() -> None:
    expected = {"forbid_url": ["localhost:3000"]}
    assert check_conflict(CONFLICT_INPUT, conflicts([WIKI]), expected)[0]
    assert check_conflict(CONFLICT_INPUT, conflicts(), expected)[0]
    assert not check_conflict(CONFLICT_INPUT, conflicts([WIKI, REPO]), expected)[0]


OWNERSHIP_INPUT: Case = {"entity": "billing", "user": "ada.ali"}


def test_ownership_without_expect_owner_rejects_a_stale_best_claim() -> None:
    expected = {"stale_owner": "team-atlas"}

    def passes(*claims: dict[str, object]) -> bool:
        return check_ownership(OWNERSHIP_INPUT, {"claims": list(claims)}, expected)[0]

    assert not passes(claim("team-atlas", stale=True), claim("omar.nguyen"))
    assert not passes(claim("team-x", stale=True))
    assert passes(claim("team-eng-billing"), claim("team-atlas"))
    assert passes()


def test_ownership_expect_owner_must_rank_first_and_the_stale_owner_below_it() -> None:
    expected = {"expect_owner": "team-eng-billing", "stale_owner": "team-atlas"}

    def passes(*claims: dict[str, object]) -> bool:
        return check_ownership(OWNERSHIP_INPUT, {"claims": list(claims)}, expected)[0]

    assert passes(claim("team-eng-billing"), claim("team-atlas", stale=True))
    assert not passes(claim("team-atlas", stale=True), claim("team-eng-billing"))
    assert not passes()


async def test_ownership_task_asks_as_the_item_user() -> None:
    evidence = Evidence(kind="catalog", url="http://wiki/catalog", detail="", visibility=frozenset({PUBLIC}))
    found = OwnerClaim(
        entity="billing", who="team-eng-billing", evidence=(evidence,), confidence=0.5, stale=False
    )
    fake = backends([found])
    assert await owner_claims(OWNERSHIP_INPUT, fake) == {
        "claims": [{"who": "team-eng-billing", "confidence": 0.5, "stale": False}]
    }
    assert isinstance(fake.ownership, FakeGraph) and fake.ownership.asked_as == ["ada.ali"]


AGENT_INPUT: Case = {"coworker": "policy-helper", "user": "ada.ali", "question": "q?"}


def test_agent_reply_needs_every_must_include_and_no_must_not_include() -> None:
    expected = {"must_include": ["20 weeks"], "must_not_include": ["16 weeks"], "rubric": "says 20 weeks"}
    assert check_agent(AGENT_INPUT, "It is 20 Weeks.", expected)[0]
    assert not check_agent(AGENT_INPUT, "It is 16 weeks.", expected)[0]
    assert not check_agent(AGENT_INPUT, "20 weeks, not 16 weeks.", expected)[0]


def test_curly_apostrophes_match_plain_ones() -> None:
    expected = {"must_include_any": ["can't", "couldn't"]}
    assert check_agent(AGENT_INPUT, "I couldn’t find that.", expected)[0]
    assert not check_agent(AGENT_INPUT, "Here it is.", expected)[0]


def test_evaluator_records_the_check_as_a_boolean_pass_score() -> None:
    passes = evaluator(check_agent)
    good = passes(input=AGENT_INPUT, output="20 weeks", expected_output={"must_include": ["20 weeks"]})
    assert (good.name, good.value, good.data_type) == ("pass", 1, "BOOLEAN")
    bad = passes(input=AGENT_INPUT, output="16 weeks", expected_output={"must_include": ["20 weeks"]})
    assert bad.value == 0
    assert bad.comment is not None and "missing ['20 weeks']" in bad.comment
