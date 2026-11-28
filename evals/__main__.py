"""Evals CLI (run from the project root).

    python -m evals run              knowledge + ownership datasets (snapshot fakes for now)
    python -m evals run --live       ... plus the agent dataset, live through the plugin
    python -m evals scheduler-demo   post this period's runbook report with the fakes

Until WS-1 merges, the knowledge layer is ``evals.fakes`` over ``.local/snapshot``.
"""

from __future__ import annotations

import sys

from evals import chat, fakes
from evals.runner import Backends, Result, run_all
from foo_coworkers.coworkers import scheduler, templates
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import connect
from foo_coworkers.observability import tracing
from foo_coworkers.settings import get_settings

USAGE = "usage: python -m evals run [--live] | python -m evals scheduler-demo"


def snapshot_backends() -> Backends:
    return Backends(
        index=fakes.SnapshotIndex(fakes.load_docs()),
        ownership=fakes.SnapshotOwnership(),
        access=fakes.SnapshotAccess(),
    )


def report(results: list[Result]) -> int:
    for r in results:
        mark = "SKIP" if r.passed is None else ("PASS" if r.passed else "FAIL")
        print(f"{mark}  {r.dataset:<10} {r.case_id:<36} {r.detail[:150]}")
    passed = sum(r.passed is True for r in results)
    failed = sum(r.passed is False for r in results)
    skipped = sum(r.passed is None for r in results)
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


def scheduler_demo() -> None:
    b = snapshot_backends()
    admin = Mattermost.login_admin()
    with connect() as conn:
        posted = scheduler.run_due(
            templates.load_all(),
            index=b.index,
            access=b.access,
            registry=DbCoworkerRegistry(conn),
            admin=admin,
            poster=scheduler.BotPoster(admin, get_settings().mm_url),
        )
    tracing.flush()
    print("posted", posted if posted else "nothing (this period's report already exists)")


def main() -> None:
    args = sys.argv[1:]
    if args in (["run"], ["run", "--live"]):
        sys.exit(report(run_all(snapshot_backends(), chat.ask if "--live" in args else None)))
    elif args == ["scheduler-demo"]:
        scheduler_demo()
    else:
        sys.exit(USAGE)


if __name__ == "__main__":
    main()
