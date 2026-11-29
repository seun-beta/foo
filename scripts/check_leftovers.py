"""List test leftovers before a hand-in or demo; exit 1 if there are any.

    uv run python scripts/check_leftovers.py

- agents in the Agents plugin that aren't provisioned coworkers (`coworkers.coworkers`);
- MCP server entries in the plugin config other than ours;
- test channels that are still open, and indexed documents from them;
- bot tokens on coworker bots other than one "citation check" token each (held by the
  running app's citation listener, revoked when it stops).
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import func, select

from foo_coworkers import db
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.models import Coworker, Document
from foo_coworkers.settings import get_settings

OUR_MCP_SERVERS = {"foo-knowledge", "foo-redmine"}  # scripts/register_mcp.py
TEST_CHANNELS = ("d19-identity-test",)  # made for the D-19 identity spike
LISTENER_TOKEN = "citation check"


async def leftovers() -> list[str]:
    settings = get_settings()
    mm = await Mattermost.login_admin(settings)
    engine = db.engine(settings.db_url)
    found: list[str] = []
    try:
        async with db.sessions(engine)() as session:
            coworkers = set(await session.scalars(select(Coworker.name)))
            indexed = await session.scalar(
                select(func.count()).where(
                    Document.container.in_(TEST_CHANNELS), Document.source == "mattermost"
                )
            )
        agents = await mm.plugin("GET", "/agents")
        found += [
            f"agent @{agent['name']} ({agent['id']})" for agent in agents if agent["name"] not in coworkers
        ]
        servers = (await mm.plugin("GET", "/admin/config"))["mcp"]["servers"] or []
        found += [
            f"MCP entry {s['name']} ({s['baseURL']})" for s in servers if s["name"] not in OUR_MCP_SERVERS
        ]
        team = await mm.team_id(settings.evals.demo_team)
        channels = {channel["name"]: channel for channel in await mm.all_channels(team)}
        found += [f"open test channel {name}" for name in TEST_CHANNELS if name in channels]
        if indexed:
            found.append(f"{indexed} indexed documents from {', '.join(TEST_CHANNELS)}")
        for agent in agents:
            tokens = await mm.api("GET", f"/users/{agent['botUserID']}/tokens")
            listener = [token for token in tokens if token["description"] == LISTENER_TOKEN]
            extra = [token for token in tokens if token["description"] != LISTENER_TOKEN] + listener[1:]
            found += [f"token {token['id']} ({token['description']}) on @{agent['name']}" for token in extra]
    finally:
        await mm.aclose()
        await engine.dispose()
    return found


def main() -> None:
    found = asyncio.run(leftovers())
    for item in found:
        print("leftover:", item)
    print(f"{len(found)} leftover(s)")
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
