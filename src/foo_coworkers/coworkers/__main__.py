"""Coworkers CLI. Scheduled reports also run every minute as a Celery beat task.

python -m foo_coworkers.coworkers provision          create or update the agents: templates/ and the /coworker form's
python -m foo_coworkers.coworkers scheduler --once   post due scheduled reports now
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable, Coroutine
from typing import Any

from foo_coworkers import db
from foo_coworkers.coworkers.form import all_templates
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.provision import Provisioner
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.services import Services
from foo_coworkers.settings import get_settings
from foo_coworkers.tasks import post_due_reports

USAGE = "usage: python -m foo_coworkers.coworkers provision | scheduler --once"


async def provision() -> None:
    settings = get_settings()
    engine = db.engine(settings.db_url)
    mm = await Mattermost.login_admin(settings)
    try:
        sessions = db.sessions(engine)
        provisioner = await Provisioner.open(mm, DbCoworkerRegistry(sessions))
        for template in await all_templates(settings, sessions):
            done = await provisioner.provision(template)
            action = "created" if done.created else "updated"
            print(f"{action} {done.name}: agent {done.agent_id}, bot {done.bot_user_id}")
    finally:
        await mm.aclose()
        await engine.dispose()


async def scheduler_once() -> None:
    services = await Services.open(get_settings())
    try:
        posted = await post_due_reports(services)
    finally:
        await services.aclose()
    print("posted", posted or "nothing (this period's reports already exist)")


COMMANDS: dict[tuple[str, ...], Callable[[], Coroutine[Any, Any, None]]] = {
    ("provision",): provision,
    ("scheduler", "--once"): scheduler_once,
}


def main() -> None:
    command = COMMANDS.get(tuple(sys.argv[1:]))
    if command is None:
        sys.exit(USAGE)
    asyncio.run(command())


if __name__ == "__main__":
    main()
