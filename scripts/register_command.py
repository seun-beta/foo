"""Register the ``/coworker`` slash command in Mattermost (D-71), idempotently, and keep its
token in ``.env`` as ``FOO_FORM__COMMAND_TOKEN``.

    uv run python scripts/register_command.py

Mattermost makes the token when the command is created; the app checks it on every
request. Run this on the host (it writes ``.env``), then recreate our containers if it
says the token changed (``docker compose -p takehome up -d``). Custom slash commands must
be enabled (``ServiceSettings.EnableCommands``, on in this stack).
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import yaml

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.settings import ROOT

TOKEN_KEY = "FOO_FORM__COMMAND_TOKEN"
COMMAND_PATH = "/coworker/command"


def read_settings_yaml() -> dict[str, Any]:
    """settings.yaml as data: the full Settings can't load before the token exists."""
    loaded: dict[str, Any] = yaml.safe_load((ROOT / "settings.yaml").read_text())
    return loaded


def env_values(path: Path) -> dict[str, str]:
    lines = path.read_text().splitlines()
    pairs = [line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#")]
    return {key.strip(): value.strip() for key, value in pairs}


def write_token(path: Path, token: str) -> None:
    """Set ``TOKEN_KEY`` in the env file, keeping every other line; the file stays 600."""
    kept = [line for line in path.read_text().splitlines() if not line.startswith(f"{TOKEN_KEY}=")]
    new = path.with_suffix(".new")
    new.write_text("\n".join([*kept, f"{TOKEN_KEY}={token}"]) + "\n")
    os.chmod(new, 0o600)
    new.replace(path)


def command_body(team_id: str, trigger: str, url: str) -> dict[str, Any]:
    return {
        "team_id": team_id,
        "trigger": trigger,
        "method": "P",
        "url": url,
        "display_name": "Coworker",
        "description": "Create an agentic coworker for your team from a template",
        "auto_complete": True,
        "auto_complete_desc": "Create a coworker from a template",
    }


async def register() -> None:
    data = read_settings_yaml()
    env = env_values(ROOT / ".env")
    app = data["app"]
    url = f"http://{app['public_host']}:{app['port']}{COMMAND_PATH}"
    trigger = data["form"]["trigger"]
    section = data["coworkers"]
    mm = await Mattermost.login_at(
        data["mm_api_url"],
        data["mm_admin_user"],
        env["FOO_MM_ADMIN_PASSWORD"],
        timeout=section["mattermost_timeout"],
        error_chars=section["error_chars"],
    )
    try:
        team_id = await mm.team_id(data["form"]["team"])
        commands = await mm.api("GET", f"/commands?team_id={team_id}&custom_only=true")
        ours = [command for command in commands if command["trigger"] == trigger]
        body = command_body(team_id, trigger, url)
        if ours:
            command = await mm.api("PUT", f"/commands/{ours[0]['id']}", {**ours[0], **body})
        else:
            command = await mm.api("POST", "/commands", body)
    finally:
        await mm.aclose()
    print(f"/{trigger} in team {data['form']['team']} -> {url} ({'updated' if ours else 'created'})")
    if env.get(TOKEN_KEY) != command["token"]:
        write_token(ROOT / ".env", command["token"])
        print(f"wrote {TOKEN_KEY} to .env: recreate our containers (docker compose -p takehome up -d)")


def main() -> None:
    asyncio.run(register())


if __name__ == "__main__":
    main()
