"""Set the stack up, idempotently: ``python -m foo_coworkers.setup <step> ...`` runs the steps in order.

prompts           seed the LLM prompts a fresh Langfuse lacks
evals             load the eval datasets and the judge into Langfuse (run on the host)
db                create foo-db's schemas and tables
plugin            the Agents plugin's LLM service, MCP and telemetry; Mattermost may call the app
reset-db          drop and re-create them (full dev mode)
coworkers         create or update the agents (templates/ and /coworker)
mcp               register our MCP servers in the Agents plugin (needs the app running)
webhooks          register the sync webhooks in Gitea, BookStack and Redmine
remove-webhooks   take them out again
command           register /coworker and write its token to .env (run on the host)
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable, Coroutine
from typing import Any

from foo_coworkers import db
from foo_coworkers.settings import get_settings
from foo_coworkers.setup import command, coworkers, evals, mcp, plugin, prompts, webhooks

STEPS: dict[str, Callable[[], Coroutine[Any, Any, None]]] = {
    "prompts": prompts.seed,
    "evals": evals.load,
    "db": lambda: db.run("create"),
    "reset-db": lambda: db.run("reset"),
    "plugin": plugin.configure,
    "coworkers": coworkers.provision,
    "mcp": mcp.register,
    "webhooks": lambda: webhooks.register(get_settings(), remove=False),
    "remove-webhooks": lambda: webhooks.register(get_settings(), remove=True),
    "command": command.register,
}


async def run(steps: list[str]) -> None:
    for step in steps:
        await STEPS[step]()


def main() -> None:
    steps = sys.argv[1:]
    if not steps or not set(steps) <= set(STEPS):
        sys.exit(__doc__)
    asyncio.run(run(steps))


if __name__ == "__main__":
    main()
