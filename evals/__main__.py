"""Evals CLI (run from the project root).

    python -m evals run              knowledge + ownership datasets against the real index
    python -m evals run --live       ... plus the agent dataset, live through the plugin,
                                     graded by substring checks and an LLM judge

Needs a crawled index (python -m foo_coworkers.knowledge crawl --full).
"""

from __future__ import annotations

import sys

from evals import chat, judge
from evals.runner import Backends, Live, Result, run_all
from foo_coworkers.knowledge import build
from foo_coworkers.settings import get_settings

USAGE = "usage: python -m evals run [--live]"


def run(live: bool) -> int:
    knowledge = build(get_settings())
    try:
        backends = Backends(index=knowledge.index, ownership=knowledge.graph, access=knowledge.access)
        return report(run_all(backends, Live(ask=chat.ask, judge=judge.judge) if live else None))
    finally:
        knowledge.close()


def report(results: list[Result]) -> int:
    detail_chars = get_settings().evals.detail_chars
    for r in results:
        mark = "SKIP" if r.passed is None else ("PASS" if r.passed else "FAIL")
        print(f"{mark}  {r.dataset:<10} {r.case_id:<36} {r.detail[:detail_chars]}")
    passed = sum(r.passed is True for r in results)
    failed = sum(r.passed is False for r in results)
    skipped = sum(r.passed is None for r in results)
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


def main() -> None:
    args = sys.argv[1:]
    if args in (["run"], ["run", "--live"]):
        sys.exit(run("--live" in args))
    else:
        sys.exit(USAGE)


if __name__ == "__main__":
    main()
