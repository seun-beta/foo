from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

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
    return {"who": who, "confidence": 0.5, "stale": stale}


class FakeIndex:
    async def search(self, query: str, *, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        return []

    async def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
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


def backends(claims: Sequence[OwnerClaim] = ()) -> Backends:
    return Backends(index=FakeIndex(), ownership=FakeGraph(list(claims)))


WIKI = "http://localhost:6875/books/engineering-handbook/page/runbook-identity"
REPO = "http://localhost:3000/foo/identity/src/branch/main/docs/credentials.md"
CONFLICT_INPUT: Case = {
    "kind": "conflict",
    "coworker": "devops",
    "user": "lee.kowalski",
    "topic": "t",
}


def conflicts(*url_sets: list[str]) -> dict[str, object]:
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


AGENT_INPUT: Case = {"user": "ada.ali", "question": "q?"}


def thread(*replies: tuple[str, str], proposed: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"replies": [{"bot": bot, "text": text} for bot, text in replies], "proposed": proposed or []}


def said(text: str) -> dict[str, Any]:
    return thread(("assistant", text))


def test_agent_reply_needs_every_must_include_and_no_must_not_include() -> None:
    expected = {"must_include": ["20 weeks"], "must_not_include": ["16 weeks"], "rubric": "says 20 weeks"}
    assert check_agent(AGENT_INPUT, said("It is 20 Weeks."), expected)[0]
    assert not check_agent(AGENT_INPUT, said("It is 16 weeks."), expected)[0]
    assert not check_agent(AGENT_INPUT, said("20 weeks, not 16 weeks."), expected)[0]


def test_curly_apostrophes_match_plain_ones() -> None:
    expected = {"must_include_any": ["can't", "couldn't"]}
    assert check_agent(AGENT_INPUT, said("I couldn’t find that."), expected)[0]
    assert not check_agent(AGENT_INPUT, said("Here it is."), expected)[0]


PR = {"bot": "devops", "tool": "foo_gitea__open_pull_request", "args": {"repo": "foo/checkout", "files": []}}


def test_a_hand_off_needs_the_coworker_to_reply_and_propose_the_tool() -> None:
    expected = {
        "expect_handoff_to": "devops",
        "expect_tool": {"name": "open_pull_request", "args_contain": {"repo": "checkout"}},
    }
    handed = thread(("assistant", "Handed to @devops."), ("devops", "Opening a draft PR."), proposed=[PR])
    assert check_agent(AGENT_INPUT, handed, expected)[0]
    assert not check_agent(AGENT_INPUT, thread(("assistant", "Ask @devops.")), expected)[0]
    other_repo = {**PR, "args": {"repo": "foo/billing"}}
    assert not check_agent(AGENT_INPUT, thread(("devops", "PR."), proposed=[other_repo]), expected)[0]


def test_no_hand_off_means_only_the_front_door_replied() -> None:
    expected = {"expect_no_handoff": True}
    assert check_agent(AGENT_INPUT, said("team-eng-checkout owns it."), expected)[0]
    handed = thread(("assistant", "Handed over."), ("devops", "Hi."))
    ok, detail = check_agent(AGENT_INPUT, handed, expected)
    assert not ok and "handed off to ['devops']" in detail


def test_evaluator_records_the_check_as_a_boolean_pass_score() -> None:
    passes = evaluator(check_agent)
    good = passes(input=AGENT_INPUT, output=said("20 weeks"), expected_output={"must_include": ["20 weeks"]})
    assert (good.name, good.value, good.data_type) == ("pass", 1, "BOOLEAN")
    bad = passes(input=AGENT_INPUT, output=said("16 weeks"), expected_output={"must_include": ["20 weeks"]})
    assert bad.value == 0
    assert bad.comment is not None and "missing '20 weeks'" in bad.comment
