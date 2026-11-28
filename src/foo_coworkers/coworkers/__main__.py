"""Coworkers CLI.

python -m foo_coworkers.coworkers provision
"""

from __future__ import annotations

import sys

from foo_coworkers.coworkers import templates
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.provision import Provisioner
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import connect

USAGE = "usage: python -m foo_coworkers.coworkers provision"


def provision() -> None:
    mm = Mattermost.login_admin()
    with connect() as conn:
        provisioner = Provisioner(mm, DbCoworkerRegistry(conn))
        for t in templates.load_all():
            p = provisioner.provision(t)
            print(
                f"{'created' if p.created else 'updated'} {p.name}: agent {p.agent_id}, bot {p.bot_user_id}"
            )


def main() -> None:
    args = sys.argv[1:]
    if args == ["provision"]:
        provision()
    else:
        sys.exit(USAGE)


if __name__ == "__main__":
    main()
