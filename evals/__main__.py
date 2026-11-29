"""Evals CLI (run from the project root).

    python -m evals run              the knowledge and ownership experiments in Langfuse
    python -m evals run --live       ... plus the agent experiment, live through the plugin;
                                     Langfuse's `judge` evaluator grades each reply

Needs a crawled index (python -m foo_coworkers.knowledge crawl --full) and the Langfuse
datasets (D-74). Results: the printed table, and the experiments in Langfuse.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime

from evals import chat
from evals.runner import Backends, Result, run_all
from foo_coworkers import db
from foo_coworkers.knowledge import KnowledgeServices
from foo_coworkers.settings import get_settings

USAGE = "usage: python -m evals run [--live]"
MARKS = {True: "PASS", False: "FAIL"}


async def run(live: bool) -> int:
    settings = get_settings()
    engine = db.engine(settings.db_url)
    services = await KnowledgeServices.open(settings)
    run_name = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    try:
        async with db.session_scope(db.sessions(engine)) as session:
            knowledge = services.knowledge(session)
            backends = Backends(index=knowledge.index, ownership=knowledge.graph, access=knowledge.access)
            results = await run_all(backends, chat.ask if live else None, run_name)
    finally:
        await services.aclose()
        await engine.dispose()
    return report(results, run_name)


def report(results: list[Result], run_name: str) -> int:
    detail_chars = get_settings().evals.detail_chars
    for result in results:
        case = f"{result.dataset:<10} {result.case_id:<46}"
        print(f"{MARKS[result.passed]}  {case} {result.detail[:detail_chars]}")
    failed = sum(not result.passed for result in results)
    print(
        f"\n{len(results) - failed} passed, {failed} failed  (Langfuse experiments: '<dataset> {run_name}')"
    )
    return 1 if failed else 0


def main() -> None:
    args = sys.argv[1:]
    if args in (["run"], ["run", "--live"]):
        sys.exit(asyncio.run(run("--live" in args)))
    else:
        sys.exit(USAGE)


if __name__ == "__main__":
    main()
