"""Coworkers CLI.

python -m foo_coworkers.coworkers provision          create or update the agents from templates/
python -m foo_coworkers.coworkers scheduler [--once]  post due scheduled reports (every minute, or once)
"""

from __future__ import annotations

import sys

from foo_coworkers.coworkers import scheduler, templates
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.provision import Provisioner
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import connect
from foo_coworkers.knowledge import build
from foo_coworkers.observability import tracing
from foo_coworkers.settings import get_settings

USAGE = "usage: python -m foo_coworkers.coworkers provision | scheduler [--once]"


def provision() -> None:
    mm = Mattermost.login_admin()
    with connect() as conn:
        provisioner = Provisioner(mm, DbCoworkerRegistry(conn))
        for t in templates.load_all():
            p = provisioner.provision(t)
            print(
                f"{'created' if p.created else 'updated'} {p.name}: agent {p.agent_id}, bot {p.bot_user_id}"
            )


def run_scheduler(once: bool) -> None:
    settings = get_settings()
    knowledge = build(settings)
    admin = Mattermost.login_admin()
    poster = scheduler.BotPoster(admin, settings.mm_url)
    with connect() as conn:
        registry = DbCoworkerRegistry(conn)

        def run_due() -> list[str]:
            posted = scheduler.run_due(
                templates.load_all(),
                index=knowledge.index,
                access=knowledge.access,
                registry=registry,
                admin=admin,
                poster=poster,
            )
            tracing.flush()
            return posted

        if once:
            print("posted", run_due() or "nothing (this period's reports already exist)")
        else:
            scheduler.loop(run_due)


def main() -> None:
    args = sys.argv[1:]
    if args == ["provision"]:
        provision()
    elif args in (["scheduler"], ["scheduler", "--once"]):
        run_scheduler(once="--once" in args)
    else:
        sys.exit(USAGE)


if __name__ == "__main__":
    main()
