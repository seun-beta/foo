"""Coworkers CLI.

python -m foo_coworkers.coworkers provision          create or update the agents from templates/
python -m foo_coworkers.coworkers scheduler [--once]  post due scheduled reports (every minute, or once)
"""

from __future__ import annotations

import sys
from collections.abc import Callable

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
        for template in templates.load_all(get_settings().coworkers.templates_dir):
            done = provisioner.provision(template)
            action = "created" if done.created else "updated"
            print(f"{action} {done.name}: agent {done.agent_id}, bot {done.bot_user_id}")


def run_scheduler(once: bool) -> None:
    settings = get_settings()
    knowledge = build(settings)
    admin = Mattermost.login_admin()
    poster = scheduler.BotPoster(admin)
    with connect() as conn:
        registry = DbCoworkerRegistry(conn)

        def run_due() -> list[str]:
            posted = scheduler.run_due(
                templates.load_all(settings.coworkers.templates_dir),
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
            scheduler.loop(run_due, settings.coworkers.poll_seconds)


COMMANDS: dict[tuple[str, ...], Callable[[], None]] = {
    ("provision",): provision,
    ("scheduler",): lambda: run_scheduler(once=False),
    ("scheduler", "--once"): lambda: run_scheduler(once=True),
}


def main() -> None:
    command = COMMANDS.get(tuple(sys.argv[1:]))
    if command is None:
        sys.exit(USAGE)
    command()


if __name__ == "__main__":
    main()
