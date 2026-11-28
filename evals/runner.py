"""Eval runner (D-24): deterministic checks over the datasets in ``evals/datasets``.

Knowledge and ownership cases run against whatever ``Backends`` they are given (the
real knowledge layer from the CLI). Agent cases run live through the Agents plugin and
are also graded by an LLM judge (D-53). Each case is recorded in Langfuse as an
evaluator observation with a ``pass`` score, so scores can be tracked over time.
"""

from __future__ import annotations

from collections.abc import Callable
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
Ask = Callable[[str, str, str], str]  # (user, coworker, question) -> reply
Judge = Callable[[str, str, str], tuple[bool, str]]  # (question, reply, rubric) -> (passed, reason)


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


def visible_hits(case: Case, b: Backends, query: str) -> list[SearchHit]:
    """Search as the case's user, in the coworker's template scope, then apply the
    audience rule (D-18) the way the MCP server does."""
    scope = coworker_scope(case["coworker"])
    ctx = dm_context(case["user"], case["coworker"])
    k = int(case.get("k", get_settings().knowledge.search_results))
    hits = b.index.search(query, ctx=ctx, scope=scope, k=k)
    readers = b.access.readers(ctx)
    return [h for h in hits if b.access.all_can_read(readers, h.visibility)]


def check_knowledge(case: Case, b: Backends) -> tuple[bool, str]:
    kind = case["kind"]
    if kind == "conflict":
        return check_conflict(case, b)
    if kind == "stale_list":
        return check_stale_list(case, b)
    hits = visible_hits(case, b, case["query"])
    urls = [h.url for h in hits]
    if kind == "search":
        ok = any(want in url for want in case["expect_any_url"] for url in urls)
        return ok, f"top urls: {urls[: get_settings().evals.top_urls_shown]}"
    if kind == "stale":
        stale = {h.url for h in hits if h.stale}
        missing = [w for w in case["expect_stale"] if not any(w in u for u in stale)]
        wrongly = [
            w
            for w in case.get("expect_fresh", [])
            if not any(w in u for u in urls) or any(w in u for u in stale)
        ]
        return not missing and not wrongly, f"not flagged: {missing}; fresh missing or flagged: {wrongly}"
    if kind == "permission":
        leaked = [u for u in urls if any(f in u for f in case["forbid_url"])]
        return not leaked, f"leaked: {leaked}"
    raise ValueError(f"unknown kind {kind!r}")


def check_conflict(case: Case, b: Backends) -> tuple[bool, str]:
    """One conflict must name every expected url, and no conflict may show a forbidden url."""
    scope = coworker_scope(case["coworker"])
    found = b.index.conflicts(case["topic"], ctx=dm_context(case["user"], case["coworker"]), scope=scope)
    url_sets = [[h.url for h in c.hits] for c in found]
    wanted = case.get("expect_conflict_urls", [])
    named = not wanted or any(all(any(w in u for u in urls) for w in wanted) for urls in url_sets)
    leaked = [u for urls in url_sets for u in urls if any(f in u for f in case.get("forbid_url", []))]
    return named and not leaked, f"{len(found)} conflict(s); {wanted} in one: {named}; leaked: {leaked}"


def check_stale_list(case: Case, b: Backends) -> tuple[bool, str]:
    """What the scheduled flagger reports: every stale item in scope whose title matches."""
    scope = coworker_scope(case["coworker"])
    ctx = dm_context(case["user"], case["coworker"])
    wanted = case["title_contains"].lower()
    urls = [h.url for h in b.index.stale(ctx=ctx, scope=scope) if wanted in h.title.lower()]
    missing = [w for w in case["expect_stale"] if not any(w in u for u in urls)]
    wrongly = [w for w in case.get("expect_fresh", []) if any(w in u for u in urls)]
    return not missing and not wrongly, f"not listed: {missing}; fresh but listed: {wrongly}"


def check_ownership(case: Case, b: Backends) -> tuple[bool, str]:
    ctx = dm_context(case.get("user", get_settings().evals.default_user), "who-owns")
    claims = b.ownership.who_owns(case["entity"], ctx=ctx)
    detail = f"claims: {[(c.who, c.confidence, 'stale' if c.stale else '') for c in claims]}"
    if "expect_owner" not in case:
        best = claims[0] if claims else None
        return best is None or (best.who != case["stale_owner"] and not best.stale), detail
    ranked = [c.who for c in claims]
    ok = bool(ranked) and ranked[0] == case["expect_owner"]
    stale_owner = case.get("stale_owner")
    if stale_owner in ranked:
        ok = ok and ranked.index(stale_owner) > 0
    return ok, detail


def check_agent(case: Case, live: Live) -> tuple[bool | None, str]:
    """Deterministic substring checks, then the LLM judge on the case's rubric (D-53).
    The case passes only if both do; the judge's verdict is also its own ``judge`` score."""
    if case.get("where") == "channel":
        return None, "needs a channel the coworker serves; the runner only posts in DMs"
    reply = live.ask(case["user"], case["coworker"], case["question"])
    text = reply.lower().replace("’", "'")  # the models write "can’t" with a curly quote
    missing = [s for s in case.get("must_include", []) if s.lower() not in text]
    any_of = case.get("must_include_any", [])
    none_of_any = bool(any_of) and not any(s.lower() in text for s in any_of)
    forbidden = [s for s in case.get("must_not_include", []) if s.lower() in text]
    checks_ok = not missing and not none_of_any and not forbidden
    evals = get_settings().evals
    with tracing.span(f"judge:{case['id']}", as_type="evaluator", input=case["rubric"]) as span:
        judged_ok, reason = live.judge(case["question"], reply, case["rubric"])
        span.update(output={"passed": judged_ok, "reason": reason})
        span.score(name="judge", value=1.0 if judged_ok else 0.0, comment=reason[: evals.score_comment_chars])
    checks = f"missing {missing}, none of {any_of if none_of_any else []}, forbidden {forbidden}"
    judged = f"judge {'PASS' if judged_ok else 'FAIL'}: {reason}"
    return checks_ok and judged_ok, f"{checks}; {judged}; reply {reply[: evals.reply_chars]!r}"


def run_case(dataset: str, case: Case, check: Callable[[Case], tuple[bool | None, str]]) -> Result:
    with tracing.span(f"eval:{dataset}:{case['id']}", as_type="evaluator", input=case) as span:
        passed, detail = check(case)
        span.update(output={"passed": passed, "detail": detail})
        if passed is not None:
            comment = detail[: get_settings().evals.score_comment_chars]
            span.score(name="pass", value=1.0 if passed else 0.0, comment=comment)
    return Result(dataset, case["id"], passed, detail)


def run_all(b: Backends, live: Live | None) -> list[Result]:
    results = [run_case("knowledge", c, lambda c: check_knowledge(c, b)) for c in load("knowledge")]
    results += [run_case("ownership", c, lambda c: check_ownership(c, b)) for c in load("ownership")]
    if live is not None:
        results += [run_case("agent", c, lambda c: check_agent(c, live)) for c in load("agent")]
    tracing.flush()
    return results
