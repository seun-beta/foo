"""Eval runner (D-24, D-74): Langfuse experiments over the Langfuse datasets ``knowledge``,
``ownership`` and ``agent``.

The cases live in Langfuse only (edit them in its UI). Each run is one experiment per
dataset: the task runs the system under test on an item's ``input`` (a search, a
``who_owns``, a question to a live coworker) and returns what it saw; the check compares
that with the item's ``expected_output`` and records a boolean ``pass`` score. Agent
replies are also graded against their rubric by the Langfuse LLM-as-judge evaluator
``judge``, which a Langfuse evaluation rule runs on agent experiments (its score arrives
in Langfuse shortly after the run, not in this process).

The Langfuse SDK runs the experiment on its own event loop in a worker thread, while our
async database session belongs to the CLI's loop, so each task sends its coroutine back
to that loop (``Experiments.on_loop``) with the experiment's trace context attached.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from langfuse import Evaluation
from langfuse.api import DatasetItem
from langfuse.experiment import ExperimentResult
from opentelemetry import context as otel_context

from foo_coworkers.contracts import AccessChecker, CallContext, KnowledgeIndex, OwnershipGraph, Scope
from foo_coworkers.coworkers import templates
from foo_coworkers.observability import tracing
from foo_coworkers.settings import get_settings

Case = dict[str, Any]
Output = Any
Ask = Callable[[str, str, str], Awaitable[str]]  # (user, coworker, question) -> reply
Task = Callable[[Case], Coroutine[Any, Any, Output]]  # an item's input -> what the system returned
Check = Callable[[Case, Output, Case], tuple[bool, str]]  # (input, output, expected) -> (passed, detail)


@dataclass(frozen=True)
class Backends:
    index: KnowledgeIndex
    ownership: OwnershipGraph
    access: AccessChecker


@dataclass(frozen=True)
class Result:
    dataset: str
    case_id: str
    passed: bool  # False also when the task raised and nothing was scored
    detail: str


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


def contains_any(text: str, parts: list[str]) -> bool:
    """At least one of ``parts`` is in ``text``."""
    return any(part in text for part in parts)


def in_any(part: str, texts: list[str]) -> bool:
    """``part`` is in at least one of ``texts``."""
    return any(part in text for text in texts)


# Tasks: run the system on an item's input and return what it saw.


async def visible_hits(case: Case, backends: Backends) -> dict[str, Any]:
    """Search as the case's user, in the coworker's template scope, then apply the
    audience rule (D-18) the way the MCP server does."""
    scope = coworker_scope(case["coworker"])
    ctx = dm_context(case["user"], case["coworker"])
    limit = int(case.get("k", get_settings().knowledge.search_results))
    hits = await backends.index.search(case["query"], ctx=ctx, scope=scope, limit=limit)
    readers = await backends.access.readers(ctx)
    shown = [hit for hit in hits if await backends.access.all_can_read(readers, hit.visibility)]
    return {"hits": [{"url": hit.url, "stale": hit.stale} for hit in shown]}


async def conflicts(case: Case, backends: Backends) -> dict[str, Any]:
    scope = coworker_scope(case["coworker"])
    ctx = dm_context(case["user"], case["coworker"])
    found = await backends.index.conflicts(case["topic"], ctx=ctx, scope=scope)
    return {"conflicts": [[hit.url for hit in conflict.hits] for conflict in found]}


async def stale_list(case: Case, backends: Backends) -> dict[str, Any]:
    """What the scheduled flagger reports: every stale item in scope whose title matches."""
    scope = coworker_scope(case["coworker"])
    ctx = dm_context(case["user"], case["coworker"])
    wanted = case["title_contains"].lower()
    stale = await backends.index.stale(ctx=ctx, scope=scope)
    return {"stale": [hit.url for hit in stale if wanted in hit.title.lower()]}


KNOWLEDGE_TASKS: dict[str, Callable[[Case, Backends], Awaitable[dict[str, Any]]]] = {
    "search": visible_hits,
    "stale": visible_hits,
    "permission": visible_hits,
    "conflict": conflicts,
    "stale_list": stale_list,
}
"""A knowledge case's ``kind`` -> its task."""


async def owner_claims(case: Case, backends: Backends) -> dict[str, Any]:
    claims = await backends.ownership.who_owns(case["entity"], ctx=dm_context(case["user"], "who-owns"))
    return {"claims": [{"who": c.who, "confidence": c.confidence, "stale": c.stale} for c in claims]}


# Checks: compare a task's output with the item's expected output.


def check_search(case: Case, output: Output, expected: Case) -> tuple[bool, str]:
    """A visible result's url contains one of ``expect_any_url``."""
    urls = [hit["url"] for hit in output["hits"]]
    ok = any(want in url for want in expected["expect_any_url"] for url in urls)
    return ok, f"top urls: {urls[: get_settings().evals.top_urls_shown]}"


def check_stale(case: Case, output: Output, expected: Case) -> tuple[bool, str]:
    """Every ``expect_stale`` result is flagged stale; every ``expect_fresh`` one is found and not."""
    urls = [hit["url"] for hit in output["hits"]]
    stale = [hit["url"] for hit in output["hits"] if hit["stale"]]
    missing = [want for want in expected["expect_stale"] if not in_any(want, stale)]
    fresh = expected.get("expect_fresh", [])
    wrongly = [want for want in fresh if not in_any(want, urls) or in_any(want, stale)]
    return not missing and not wrongly, f"not flagged: {missing}; fresh missing or flagged: {wrongly}"


def check_permission(case: Case, output: Output, expected: Case) -> tuple[bool, str]:
    """No visible result's url contains one of ``forbid_url``."""
    leaked = [hit["url"] for hit in output["hits"] if contains_any(hit["url"], expected["forbid_url"])]
    return not leaked, f"leaked: {leaked}"


def check_conflict(case: Case, output: Output, expected: Case) -> tuple[bool, str]:
    """One conflict must name every expected url, and no conflict may show a forbidden url."""
    url_sets: list[list[str]] = output["conflicts"]
    wanted = expected.get("expect_conflict_urls", [])
    named = not wanted or any(all(in_any(want, urls) for want in wanted) for urls in url_sets)
    forbidden = expected.get("forbid_url", [])
    leaked = [url for urls in url_sets for url in urls if contains_any(url, forbidden)]
    return named and not leaked, f"{len(url_sets)} conflict(s); {wanted} in one: {named}; leaked: {leaked}"


def check_stale_list(case: Case, output: Output, expected: Case) -> tuple[bool, str]:
    urls: list[str] = output["stale"]
    missing = [want for want in expected["expect_stale"] if not in_any(want, urls)]
    wrongly = [want for want in expected.get("expect_fresh", []) if in_any(want, urls)]
    return not missing and not wrongly, f"not listed: {missing}; fresh but listed: {wrongly}"


KNOWLEDGE_CHECKS: dict[str, Check] = {
    "search": check_search,
    "stale": check_stale,
    "permission": check_permission,
    "conflict": check_conflict,
    "stale_list": check_stale_list,
}
"""A knowledge case's ``kind`` -> its check."""


def check_knowledge(case: Case, output: Output, expected: Case) -> tuple[bool, str]:
    return KNOWLEDGE_CHECKS[case["kind"]](case, output, expected)


def check_ownership(case: Case, output: Output, expected: Case) -> tuple[bool, str]:
    claims: list[dict[str, Any]] = output["claims"]
    detail = f"claims: {[(c['who'], c['confidence'], 'stale' if c['stale'] else '') for c in claims]}"
    if "expect_owner" not in expected:
        best = claims[0] if claims else None
        return best is None or (best["who"] != expected["stale_owner"] and not best["stale"]), detail
    ranked = [claim["who"] for claim in claims]
    ok = bool(ranked) and ranked[0] == expected["expect_owner"]
    stale_owner = expected.get("stale_owner")
    if stale_owner in ranked:
        ok = ok and ranked.index(stale_owner) > 0
    return ok, detail


def check_agent(case: Case, output: Output, expected: Case) -> tuple[bool, str]:
    """Deterministic substring checks on the reply; the rubric is graded by Langfuse's ``judge``."""
    text = str(output).lower().replace("’", "'")  # the models write "can’t" with a curly quote
    missing = [phrase for phrase in expected.get("must_include", []) if phrase.lower() not in text]
    any_of = expected.get("must_include_any", [])
    none_of_any = bool(any_of) and not any(phrase.lower() in text for phrase in any_of)
    forbidden = [phrase for phrase in expected.get("must_not_include", []) if phrase.lower() in text]
    detail = f"missing {missing}, none of {any_of if none_of_any else []}, forbidden {forbidden}"
    return not missing and not none_of_any and not forbidden, detail


def evaluator(check: Check) -> Callable[..., Evaluation]:
    """A Langfuse item evaluator that records ``check`` as the boolean ``pass`` score."""

    def passes(*, input: Case, output: Output, expected_output: Case, **_: Any) -> Evaluation:
        ok, detail = check(input, output, expected_output)
        comment = detail[: get_settings().evals.score_comment_chars]
        return Evaluation(name="pass", value=1 if ok else 0, data_type="BOOLEAN", comment=comment)

    return passes


@dataclass(frozen=True)
class Experiments:
    """Runs one Langfuse experiment per dataset, with tasks executed on ``loop``."""

    loop: asyncio.AbstractEventLoop
    run_name: str

    def on_loop(self, coro: Coroutine[Any, Any, Output]) -> Output:
        """Run ``coro`` on the CLI's loop from the SDK's thread, inside the current trace."""
        trace_context = otel_context.get_current()

        async def traced() -> Output:
            token = otel_context.attach(trace_context)
            try:
                return await coro
            finally:
                otel_context.detach(token)

        return asyncio.run_coroutine_threadsafe(traced(), self.loop).result()

    def run_sync(self, dataset: str, task: Task, check: Check) -> list[Result]:
        langfuse = tracing.client()
        items = [item for item in langfuse.get_dataset(dataset).items if item.status == "ACTIVE"]
        result: ExperimentResult = langfuse.run_experiment(
            name=dataset,
            run_name=f"{dataset} {self.run_name}",
            data=items,
            task=lambda *, item, **_: self.on_loop(task(item.input)),
            evaluators=[evaluator(check)],
            max_concurrency=1,  # one database session; the plugin answers one DM at a time anyway
        )
        scored = {
            item_result.item.id: next(e for e in item_result.evaluations if e.name == "pass")
            for item_result in result.item_results
            if isinstance(item_result.item, DatasetItem)  # always: the data is a dataset's items
            and any(e.name == "pass" for e in item_result.evaluations)
        }
        return [
            Result(dataset, item.id, bool(scored[item.id].value), scored[item.id].comment or "")
            if item.id in scored
            else Result(dataset, item.id, False, "task failed: no score (see the experiment in Langfuse)")
            for item in items
        ]

    async def run(self, dataset: str, task: Task, check: Check) -> list[Result]:
        return await asyncio.to_thread(self.run_sync, dataset, task, check)


async def run_all(backends: Backends, ask: Ask | None, run_name: str) -> list[Result]:
    """The knowledge and ownership experiments, and the agent one if ``ask`` is given."""

    async def knowledge(case: Case) -> Output:
        return await KNOWLEDGE_TASKS[case["kind"]](case, backends)

    async def ownership(case: Case) -> Output:
        return await owner_claims(case, backends)

    experiments = Experiments(loop=asyncio.get_running_loop(), run_name=run_name)
    results = await experiments.run("knowledge", knowledge, check_knowledge)
    results += await experiments.run("ownership", ownership, check_ownership)
    if ask is not None:

        async def agent(case: Case) -> Output:
            return await ask(case["user"], case["coworker"], case["question"])

        results += await experiments.run("agent", agent, check_agent)
    tracing.flush()
    return results
