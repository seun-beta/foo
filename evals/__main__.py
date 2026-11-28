"""Evals CLI (run from the project root).

    python -m evals run              knowledge + ownership datasets against the real index
    python -m evals run --live       ... plus the agent dataset, live through the plugin,
                                     graded by substring checks and an LLM judge

Needs a crawled index (python -m foo_coworkers.knowledge crawl --full).
"""

from __future__ import annotations

import asyncio
import sys

from evals import chat, judge
from evals.runner import Backends, Live, Result, run_all
from foo_coworkers import db
from foo_coworkers.knowledge import KnowledgeServices
from foo_coworkers.settings import get_settings

USAGE = "usage: python -m evals run [--live]"
MARKS = {True: "PASS", False: "FAIL", None: "SKIP"}


async def run(live: bool) -> int:
    settings = get_settings()
    engine = db.engine(settings.db_url)
    services = await KnowledgeServices.open(settings)
    try:
        async with db.session_scope(db.sessions(engine)) as session:
            knowledge = services.knowledge(session)
            backends = Backends(index=knowledge.index, ownership=knowledge.graph, access=knowledge.access)
            results = await run_all(backends, Live(ask=chat.ask, judge=judge.judge) if live else None)
    finally:
        await services.aclose()
        await engine.dispose()
    return report(results)


def report(results: list[Result]) -> int:
    detail_chars = get_settings().evals.detail_chars
    for result in results:
        mark = MARKS[result.passed]
        print(f"{mark}  {result.dataset:<10} {result.case_id:<36} {result.detail[:detail_chars]}")
    passed = sum(result.passed is True for result in results)
    failed = sum(result.passed is False for result in results)
    skipped = sum(result.passed is None for result in results)
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


def main() -> None:
    args = sys.argv[1:]
    if args in (["run"], ["run", "--live"]):
        sys.exit(asyncio.run(run("--live" in args)))
    else:
        sys.exit(USAGE)


if __name__ == "__main__":
    main()
