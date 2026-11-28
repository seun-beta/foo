"""Eval runner (D-24): deterministic checks over the datasets in ``evals/datasets``.

Knowledge and ownership cases run against whatever ``Backends`` they are given (the
real knowledge layer from the CLI). Agent cases run live through the Agents plugin and
are also graded by an LLM judge (D-53). Each case is recorded in Langfuse as an
evaluator observation with a ``pass`` score, so scores can be tracked over time.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from foo_coworkers.contracts import (
    AccessChecker,
    CallContext,
    KnowledgeIndex,
    OwnershipGraph,
    Scope,
    SearchHit,
)
from foo_coworkers.coworkers import templates
from foo_coworkers.observability import tracing
from foo_coworkers.settings import get_settings

DATASETS = Path(__file__).parent / "datasets"

Case = dict[str, Any]
Ask = Callable[[str, str, str], Awaitable[str]]  # (user, coworker, question) -> reply
Judge = Callable[
    [str, str, str], Awaitable[tuple[bool, str]]
]  # (question, reply, rubric) -> (passed, reason)
Check = Callable[[Case], Awaitable[tuple[bool | None, str]]]


@dataclass(frozen=True)
class Backends:
    index: KnowledgeIndex
    ownership: OwnershipGraph
    access: AccessChecker


@dataclass(frozen=True)
class Live:
    """What the agent cases need: a way to ask a coworker, and the judge."""

    ask: Ask
    judge: Judge


@dataclass(frozen=True)
class Result:
    dataset: str
    case_id: str
    passed: bool | None  # None = skipped
    detail: str


def load(name: str) -> list[Case]:
    cases = yaml.safe_load((DATASETS / f"{name}.yaml").read_text())
    assert isinstance(cases, list)
    return cases


def dm_context(user: str, coworker: str) -> CallContext:
    """A DM between ``user`` and the coworker: the requester is the only reader."""
    return CallContext(
        user_id=f"eval:{user}",
        username=user,
        channel_id=f"eval-dm:{user}:{coworker}",
        channel_type="D",
        team_id="eval",
        bot_user_id=f"eval-bot:{coworker}",
    )


def coworker_scope(coworker: str) -> Scope:
    """The scope in the coworker's template."""
    return templates.load(get_settings().coworkers.templates_dir / f"{coworker}.yaml").scope


async def visible_hits(case: Case, backends: Backends, query: str) -> list[SearchHit]:
    """Search as the case's user, in the coworker's template scope, then apply the
    audience rule (D-18) the way the MCP server does."""
    scope = coworker_scope(case["coworker"])
    ctx = dm_context(case["user"], case["coworker"])
    limit = int(case.get("k", get_settings().knowledge.search_results))
    hits = await backends.index.search(query, ctx=ctx, scope=scope, limit=limit)
    readers = await backends.access.readers(ctx)
    return [hit for hit in hits if await backends.access.all_can_read(readers, hit.visibility)]


def contains_any(text: str, parts: list[str]) -> bool:
    """At least one of ``parts`` is in ``text``."""
    return any(part in text for part in parts)


def in_any(part: str, texts: list[str]) -> bool:
    """``part`` is in at least one of ``texts``."""
    return any(part in text for text in texts)


async def check_search(case: Case, backends: Backends) -> tuple[bool, str]:
    """A visible result's url contains one of ``expect_any_url``."""
    urls = [hit.url for hit in (await visible_hits(case, backends, case["query"]))]
    ok = any(want in url for want in case["expect_any_url"] for url in urls)
    return ok, f"top urls: {urls[: get_settings().evals.top_urls_shown]}"


async def check_stale(case: Case, backends: Backends) -> tuple[bool, str]:
    """Every ``expect_stale`` result is flagged stale; every ``expect_fresh`` one is found and not."""
    hits = await visible_hits(case, backends, case["query"])
    urls = [hit.url for hit in hits]
    stale = [hit.url for hit in hits if hit.stale]
    missing = [want for want in case["expect_stale"] if not in_any(want, stale)]
    wrongly = [want for want in case.get("expect_fresh", []) if not in_any(want, urls) or in_any(want, stale)]
    return not missing and not wrongly, f"not flagged: {missing}; fresh missing or flagged: {wrongly}"


async def check_permission(case: Case, backends: Backends) -> tuple[bool, str]:
    """No visible result's url contains one of ``forbid_url``."""
    urls = [hit.url for hit in (await visible_hits(case, backends, case["query"]))]
    leaked = [url for url in urls if contains_any(url, case["forbid_url"])]
    return not leaked, f"leaked: {leaked}"


async def check_conflict(case: Case, backends: Backends) -> tuple[bool, str]:
    """One conflict must name every expected url, and no conflict may show a forbidden url."""
    scope = coworker_scope(case["coworker"])
    ctx = dm_context(case["user"], case["coworker"])
    found = await backends.index.conflicts(case["topic"], ctx=ctx, scope=scope)
    url_sets = [[hit.url for hit in conflict.hits] for conflict in found]
    wanted = case.get("expect_conflict_urls", [])
    named = not wanted or any(all(in_any(want, urls) for want in wanted) for urls in url_sets)
    forbidden = case.get("forbid_url", [])
    leaked = [url for urls in url_sets for url in urls if contains_any(url, forbidden)]
    return named and not leaked, f"{len(found)} conflict(s); {wanted} in one: {named}; leaked: {leaked}"


async def check_stale_list(case: Case, backends: Backends) -> tuple[bool, str]:
    """What the scheduled flagger reports: every stale item in scope whose title matches."""
    scope = coworker_scope(case["coworker"])
    ctx = dm_context(case["user"], case["coworker"])
    wanted = case["title_contains"].lower()
    urls = [
        hit.url for hit in await backends.index.stale(ctx=ctx, scope=scope) if wanted in hit.title.lower()
    ]
    missing = [want for want in case["expect_stale"] if not in_any(want, urls)]
    wrongly = [want for want in case.get("expect_fresh", []) if in_any(want, urls)]
    return not missing and not wrongly, f"not listed: {missing}; fresh but listed: {wrongly}"


KNOWLEDGE_CHECKS: dict[str, Callable[[Case, Backends], Awaitable[tuple[bool, str]]]] = {
    "search": check_search,
    "stale": check_stale,
    "permission": check_permission,
    "conflict": check_conflict,
    "stale_list": check_stale_list,
}
"""A knowledge case's ``kind`` -> its check."""


async def check_knowledge(case: Case, backends: Backends) -> tuple[bool, str]:
    kind = case["kind"]
    if kind not in KNOWLEDGE_CHECKS:
        raise ValueError(f"unknown kind {kind!r}")
    return await KNOWLEDGE_CHECKS[kind](case, backends)


async def check_ownership(case: Case, backends: Backends) -> tuple[bool, str]:
    ctx = dm_context(case.get("user", get_settings().evals.default_user), "who-owns")
    claims = await backends.ownership.who_owns(case["entity"], ctx=ctx)
    detail = f"claims: {[(claim.who, claim.confidence, 'stale' if claim.stale else '') for claim in claims]}"
    if "expect_owner" not in case:
        best = claims[0] if claims else None
        return best is None or (best.who != case["stale_owner"] and not best.stale), detail
    ranked = [claim.who for claim in claims]
    ok = bool(ranked) and ranked[0] == case["expect_owner"]
    stale_owner = case.get("stale_owner")
    if stale_owner in ranked:
        ok = ok and ranked.index(stale_owner) > 0
    return ok, detail


async def check_agent(case: Case, live: Live) -> tuple[bool | None, str]:
    """Deterministic substring checks, then the LLM judge on the case's rubric (D-53).
    The case passes only if both do; the judge's verdict is also its own ``judge`` score."""
    if case.get("where") == "channel":
        return None, "needs a channel the coworker serves; the runner only posts in DMs"
    reply = await live.ask(case["user"], case["coworker"], case["question"])
    text = reply.lower().replace("’", "'")  # the models write "can’t" with a curly quote
    missing = [phrase for phrase in case.get("must_include", []) if phrase.lower() not in text]
    any_of = case.get("must_include_any", [])
    none_of_any = bool(any_of) and not any(phrase.lower() in text for phrase in any_of)
    forbidden = [phrase for phrase in case.get("must_not_include", []) if phrase.lower() in text]
    checks_ok = not missing and not none_of_any and not forbidden
    evals = get_settings().evals
    with tracing.span(f"judge:{case['id']}", as_type="evaluator", input=case["rubric"]) as span:
        judged_ok, reason = await live.judge(case["question"], reply, case["rubric"])
        span.update(output={"passed": judged_ok, "reason": reason})
        span.score(name="judge", value=1.0 if judged_ok else 0.0, comment=reason[: evals.score_comment_chars])
    checks = f"missing {missing}, none of {any_of if none_of_any else []}, forbidden {forbidden}"
    judged = f"judge {'PASS' if judged_ok else 'FAIL'}: {reason}"
    return checks_ok and judged_ok, f"{checks}; {judged}; reply {reply[: evals.reply_chars]!r}"


async def run_case(dataset: str, case: Case, check: Check) -> Result:
    with tracing.span(f"eval:{dataset}:{case['id']}", as_type="evaluator", input=case) as span:
        passed, detail = await check(case)
        span.update(output={"passed": passed, "detail": detail})
        if passed is not None:
            comment = detail[: get_settings().evals.score_comment_chars]
            span.score(name="pass", value=1.0 if passed else 0.0, comment=comment)
    return Result(dataset, case["id"], passed, detail)


async def run_all(backends: Backends, live: Live | None) -> list[Result]:
    async def knowledge(case: Case) -> tuple[bool | None, str]:
        return await check_knowledge(case, backends)

    async def ownership(case: Case) -> tuple[bool | None, str]:
        return await check_ownership(case, backends)

    results = [await run_case("knowledge", case, knowledge) for case in load("knowledge")]
    results += [await run_case("ownership", case, ownership) for case in load("ownership")]
    if live is not None:

        async def agent(case: Case) -> tuple[bool | None, str]:
            return await check_agent(case, live)

        results += [await run_case("agent", case, agent) for case in load("agent")]
    tracing.flush()
    return results
