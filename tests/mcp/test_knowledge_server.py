import json
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from foo_coworkers.contracts import PUBLIC, CallContext, Conflict, Evidence, OwnerClaim, Scope, SearchHit
from foo_coworkers.mcp.fakes import FakeGraph, StaticRegistry
from foo_coworkers.mcp.guard import RefusedError
from foo_coworkers.mcp.knowledge_server import KnowledgeTools
from tests.mcp.conftest import (
    ADA,
    BOT,
    COWORKER,
    DM,
    HELP_IT,
    LEE,
    OTHER_BOT,
    PAYROLL,
    PRIVATE_ENG,
    PRIVATE_MIXED,
    Env,
    headers,
    hit,
    make_guard,
    meta,
)

PUBLIC_DOC = hit("public-doc", {PUBLIC}, "bookstack", "it")
ENG_DOC = hit("eng-doc", {"redmine:project:eng"})


@dataclass
class FixedIndex:
    """Returns the same hits whatever is asked, so the server's own checks are tested."""

    hits: list[SearchHit]
    conflict_list: list[Conflict] = field(default_factory=list)
    scopes: list[Scope] = field(default_factory=list)
    fail: bool = False

    async def search(self, query: str, *, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        if self.fail:
            raise RuntimeError("index down")
        self.scopes.append(scope)
        return self.hits

    async def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]:
        return self.conflict_list

    async def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        for doc in self.hits:
            if doc.doc_id == doc_id:
                return doc
        raise KeyError(doc_id)


def tools(env: Env, index: FixedIndex, graph: FakeGraph | None = None) -> KnowledgeTools:
    return KnowledgeTools(
        env.guard,
        index,
        graph or FakeGraph({}),
        StaticRegistry({}),
        search_results=8,
        ask_when_unclear="eng-all",
    )


async def search(env: Env, index: FixedIndex, call_meta: dict[str, Any], user: str = LEE) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(
        await tools(env, index).search_knowledge(headers(user), call_meta, "refunds")
    )
    return result


def ids(result: dict[str, Any]) -> list[str]:
    return [found["doc_id"] for found in result["results"]]


# --- Refusal without trusted context ---------------------------------------------------


@pytest.mark.parametrize(
    ("request_headers", "call_meta"),
    [
        ({"X-Mattermost-UserID": LEE}, meta()),  # no shared secret
        ({"X-Foo-Mcp-Key": "wrong", "X-Mattermost-UserID": LEE}, meta()),
        (None, meta()),  # no headers at all
        (headers(), None),  # no _meta (stock plugin)
        (headers(), meta(user_id=ADA)),  # _meta requester differs from the header
        (headers("x" * 26), meta(user_id="x" * 26)),  # unknown Mattermost user
    ],
)
async def test_refuses_without_trusted_context(
    env: Env, request_headers: dict[str, str] | None, call_meta: dict[str, Any] | None
) -> None:
    index = FixedIndex([PUBLIC_DOC])
    with pytest.raises(RefusedError, match="no trusted Mattermost context"):
        await tools(env, index).search_knowledge(request_headers, call_meta, "refunds")
    assert index.scopes == []  # the index was never asked
    assert env.audit.entries == []  # no context, so no audit row (logged instead)


async def test_refuses_unknown_coworker_and_audits_it(env: Env) -> None:
    with pytest.raises(RefusedError, match="not a registered coworker"):
        await search(env, FixedIndex([PUBLIC_DOC]), meta(bot=OTHER_BOT))
    [entry] = env.audit.entries
    assert (entry.outcome, entry.detail, entry.ctx.bot_user_id) == (
        "refused",
        "unknown coworker bot",
        OTHER_BOT,
    )


async def test_refuses_in_a_denylisted_channel(env: Env) -> None:
    index = FixedIndex([PUBLIC_DOC])
    with pytest.raises(RefusedError, match="restricted"):
        await search(env, index, meta(PAYROLL, "P"))
    assert index.scopes == []
    assert env.audit.entries[0].outcome == "refused"


# --- Scope (D-04) and denylist (D-05) --------------------------------------------------


async def test_passes_the_coworkers_scope_and_drops_hits_outside_it(env: Env) -> None:
    index = FixedIndex(
        [
            PUBLIC_DOC,
            hit("finance-doc", {PUBLIC}, "redmine", "finance"),
            hit("repo", {PUBLIC}, "gitea", "foo/x"),
        ]
    )
    result = await search(env, index, meta())
    assert index.scopes == [COWORKER.scope]
    assert ids(result) == ["public-doc"]
    assert result["held_back"] == 0  # scope drops are not audience hold-backs


async def test_drops_denylisted_hits_even_inside_scope(env: Env) -> None:
    # The coworker's scope includes the Redmine "people" project, but the denylist wins.
    index = FixedIndex([PUBLIC_DOC, hit("hr-case", {PUBLIC}, "redmine", "people")])
    assert ids(await search(env, index, meta())) == ["public-doc"]


# --- Audience rule (D-18) --------------------------------------------------------------


async def test_dm_audience_is_the_requester(env: Env) -> None:
    index = FixedIndex([PUBLIC_DOC, ENG_DOC])
    assert ids(await search(env, index, meta(DM, "D"))) == ["public-doc", "eng-doc"]
    result = await search(env, index, meta(DM, "D", user_id=ADA), user=ADA)
    assert ids(result) == ["public-doc"]
    assert result["held_back"] == 1


async def test_private_channel_audience_is_every_member(env: Env) -> None:
    index = FixedIndex([PUBLIC_DOC, ENG_DOC])
    assert ids(await search(env, index, meta(PRIVATE_ENG, "P"))) == ["public-doc", "eng-doc"]
    mixed = await search(env, index, meta(PRIVATE_MIXED, "G"))  # ada.ali is in this one
    assert ids(mixed) == ["public-doc"]
    assert mixed["held_back"] == 1
    assert "direct message" in mixed["note"]


async def test_public_channel_audience_is_the_whole_team(env: Env) -> None:
    result = await search(env, FixedIndex([PUBLIC_DOC, ENG_DOC]), meta(HELP_IT, "O"))
    assert ids(result) == ["public-doc"]
    assert result["held_back"] == 1
    assert "public channel" in result["note"]


async def test_results_carry_visibility_and_citation(env: Env) -> None:
    [first] = (await search(env, FixedIndex([ENG_DOC]), meta()))["results"]
    assert first["visible_to"] == ["redmine:project:eng"]
    assert first["citation"] == "http://x/eng-doc"


async def test_get_document_applies_the_audience_rule(env: Env) -> None:
    knowledge_tools = tools(env, FixedIndex([ENG_DOC]))
    assert (
        json.loads(await knowledge_tools.get_document(headers(), meta(), "eng-doc"))["text"]
        == "text about refunds"
    )
    with pytest.raises(RefusedError, match="direct message"):
        await knowledge_tools.get_document(headers(), meta(HELP_IT, "O"), "eng-doc")
    with pytest.raises(RefusedError, match="No document"):
        await knowledge_tools.get_document(headers(), meta(), "missing")


async def test_conflicts_show_only_what_the_audience_may_see(env: Env) -> None:
    conflict = Conflict("refunds", (PUBLIC_DOC, ENG_DOC), "they disagree")
    knowledge_tools = tools(env, FixedIndex([], [conflict]))
    in_dm = json.loads(await knowledge_tools.find_conflicts(headers(), meta(), "refunds"))
    assert [source["doc_id"] for source in in_dm["conflicts"][0]["sources"]] == ["public-doc", "eng-doc"]
    in_public = json.loads(await knowledge_tools.find_conflicts(headers(), meta(HELP_IT, "O"), "refunds"))
    assert [source["doc_id"] for source in in_public["conflicts"][0]["sources"]] == ["public-doc"]
    assert in_public["held_back"] == 1


# --- Ownership and routing -------------------------------------------------------------

ENG_ONLY = frozenset({"redmine:project:eng"})
EVERYONE = frozenset({PUBLIC})
CLAIMS = FakeGraph(
    {
        "billing": [
            OwnerClaim(
                "billing",
                "team-eng-billing",
                (
                    Evidence("codeowners", "http://c", "*", ENG_ONLY),
                    Evidence("chat", "http://p", "ours", EVERYONE),
                ),
                0.9,
                "team-eng-billing",
            ),
            OwnerClaim(
                "billing",
                "team-atlas",
                (Evidence("catalog", "http://w", "old", EVERYONE, True),),
                0.2,
                stale=True,
            ),
            OwnerClaim("billing", "sam.eng", (Evidence("assignee", "http://t", "assignee", ENG_ONLY),), 0.1),
        ]
    }
)


async def test_who_owns_reports_disagreement(env: Env) -> None:
    result = json.loads(await tools(env, FixedIndex([]), CLAIMS).who_owns(headers(), meta(), "billing"))
    assert [claim["who"] for claim in result["claims"]] == ["team-eng-billing", "team-atlas", "sam.eng"]
    assert result["disputed"] is True
    assert result["held_back"] == 0
    assert result["claims"][0]["evidence"][0]["visible_to"] == ["redmine:project:eng"]


async def test_who_owns_applies_the_audience_rule_to_evidence(env: Env) -> None:
    result = json.loads(
        await tools(env, FixedIndex([]), CLAIMS).who_owns(headers(), meta(HELP_IT, "O"), "billing")
    )
    # The eng-only CODEOWNERS evidence is held back; sam.eng's claim had only eng-only evidence, so it goes.
    assert [claim["who"] for claim in result["claims"]] == ["team-eng-billing", "team-atlas"]
    assert [item["citation"] for item in result["claims"][0]["evidence"]] == ["http://p"]
    assert result["held_back"] == 2
    assert "public channel" in result["note"]
    assert env.audit.entries[-1].detail == "claims=2 held_back=2"


async def test_route_request_names_the_best_owner_and_channel(env: Env) -> None:
    knowledge_tools = tools(env, FixedIndex([]), CLAIMS)
    route = json.loads(await knowledge_tools.route_request(headers(), meta(), "billing"))
    assert (route["route_to"], route["channel"], route["other_claims"]) == (
        "team-eng-billing",
        "team-eng-billing",
        ["team-atlas", "sam.eng"],
    )
    assert route["evidence"] == ["http://c", "http://p"]
    assert json.loads(await knowledge_tools.route_request(headers(), meta(), "nothing"))["route_to"] is None


async def test_route_request_uses_only_evidence_the_audience_may_see(env: Env) -> None:
    only_eng = FakeGraph(
        {"x": [OwnerClaim("x", "sam.eng", (Evidence("assignee", "http://t", "a", ENG_ONLY),), 0.5)]}
    )
    knowledge_tools = tools(env, FixedIndex([]), only_eng)
    route = json.loads(await knowledge_tools.route_request(headers(), meta(HELP_IT, "O"), "x"))
    assert route["route_to"] is None
    assert "direct message" in route["note"]
    in_public = json.loads(await knowledge_tools.route_request(headers(), meta(HELP_IT, "O"), "nothing"))
    assert in_public["note"] == "No owner is known for 'nothing'."


STALE_ONLY = FakeGraph(
    {
        "billing": [
            OwnerClaim(
                "billing",
                "team-atlas",
                (
                    Evidence(
                        "catalog", "http://w", "catalog [stale: team-atlas was dissolved]", EVERYONE, True
                    ),
                ),
                0.06,
                stale=True,
            ),
            OwnerClaim(
                "billing", "sam.eng", (Evidence("assignee", "http://t", "assigned #1", EVERYONE),), 0.1
            ),
        ]
    }
)


async def test_route_request_never_routes_to_a_stale_team(env: Env) -> None:
    route = json.loads(
        await tools(env, FixedIndex([]), STALE_ONLY).route_request(headers(), meta(), "billing")
    )
    assert (route["route_to"], route["ownership"], route["ask_in"]) == (None, "unclear", "eng-all")
    [candidate] = route["stale_candidates"]
    assert candidate["who"] == "team-atlas" and candidate["stale"]
    assert candidate["evidence"][0]["detail"] == "catalog [stale: team-atlas was dissolved]"
    assert route["other_claims"] == ["sam.eng"]
    assert route["note"] == (
        "Ownership of 'billing' is unclear: every team claim found rests on stale evidence"
        " (team-atlas), so don't name any of them as the owner. Ask in ~eng-all."
    )
    assert env.audit.entries[-1].detail == "ownership unclear held_back=0"


async def test_route_request_is_unclear_when_the_current_claim_is_held_back(env: Env) -> None:
    current_eng_only = FakeGraph(
        {
            "billing": [
                OwnerClaim(
                    "billing",
                    "team-eng-billing",
                    (Evidence("codeowners", "http://c", "*", ENG_ONLY),),
                    0.9,
                    "team-eng-billing",
                ),
                *STALE_ONLY.claims["billing"],
            ]
        }
    )
    knowledge_tools = tools(env, FixedIndex([]), current_eng_only)
    route = json.loads(await knowledge_tools.route_request(headers(), meta(HELP_IT, "O"), "billing"))
    assert (route["route_to"], route["ownership"]) == (None, "unclear")
    assert [candidate["who"] for candidate in route["stale_candidates"]] == ["team-atlas"]
    assert route["held_back"] == 1
    assert "direct message" in route["note"]
    in_dm = json.loads(await knowledge_tools.route_request(headers(), meta(), "billing"))
    assert in_dm["route_to"] == "team-eng-billing"


# --- Audit (D-15) ----------------------------------------------------------------------


async def test_audits_each_successful_call(env: Env) -> None:
    await search(env, FixedIndex([PUBLIC_DOC, ENG_DOC]), meta(HELP_IT, "O"))
    [entry] = env.audit.entries
    assert entry.tool == "search_knowledge"
    assert entry.outcome == "ok"
    assert entry.arguments == {"query": "refunds"}
    assert entry.result_doc_ids == ("public-doc",)
    assert entry.detail == "shown=1 held_back=1"
    assert (entry.ctx.username, entry.ctx.channel_type, entry.ctx.bot_user_id) == ("lee.kowalski", "O", BOT)


async def test_audits_errors(env: Env) -> None:
    with pytest.raises(RuntimeError):
        await search(env, FixedIndex([], fail=True), meta())
    assert env.audit.entries[0].outcome == "error"


# --- Routing (D-77) and pause (D-84) ---------------------------------------------------

DESK = replace(
    COWORKER,
    name="it-helpdesk",
    bot_user_id=OTHER_BOT,
    display_name="IT Helpdesk",
    routing="IT.",
    where="~help-it",
)
PAUSED = replace(COWORKER, name="old-desk", bot_user_id="z" * 26, paused=True)


async def test_find_coworker_lists_the_other_unpaused_coworkers(env: Env) -> None:
    registry = StaticRegistry({c.bot_user_id: c for c in (COWORKER, DESK, PAUSED)})
    knowledge_tools = KnowledgeTools(env.guard, FixedIndex([]), FakeGraph({}), registry, 8, "eng-all")
    out = await knowledge_tools.find_coworker(headers(), meta())
    assert out == "- @it-helpdesk (IT Helpdesk): IT. Can be used: ~help-it."


async def test_a_paused_coworker_is_refused_and_audited(env: Env) -> None:
    env.guard = make_guard(env.access, env.audit, replace(COWORKER, paused=True))
    with pytest.raises(RefusedError, match="paused"):
        await search(env, FixedIndex([PUBLIC_DOC]), meta())
    [entry] = env.audit.entries
    assert (entry.outcome, entry.detail) == ("refused", "coworker paused")


async def test_results_carry_a_markdown_link(env: Env) -> None:
    result = await search(env, FixedIndex([PUBLIC_DOC]), meta())
    assert result["results"][0]["link"] == "[public-doc](http://x/public-doc)"
