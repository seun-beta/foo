"""Register the ``/coworker`` slash command (D-71), idempotently. Mattermost makes its token, which
the app checks on every request: it goes into ``.env``, then recreate our containers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.settings import ROOT, FormSettings, Settings

TOKEN_KEY = "FOO_FORM__COMMAND_TOKEN"
COMMAND_PATH = "/coworker/command"


def env_values(path: Path) -> dict[str, str]:
    lines = path.read_text().splitlines()
    pairs = [line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#")]
    return {key.strip(): value.strip() for key, value in pairs}


def write_token(path: Path, token: str) -> None:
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
        "auto_complete_desc": "Create a coworker from a template, or pause or resume one you own",
        "auto_complete_hint": "[pause|resume <name>]",
    }


async def register() -> None:
    # Registering is what makes the token, so Settings can't require it yet.
    settings = Settings(form=FormSettings(command_token=""))  # type: ignore[call-arg]
    env = env_values(ROOT / ".env")
    url = settings.app.public_url + COMMAND_PATH
    trigger = settings.form.trigger
    mm = await Mattermost.login_admin(settings)
    try:
        team_id = await mm.team_id(settings.form.team)
        commands = await mm.api("GET", f"/commands?team_id={team_id}&custom_only=true")
        ours = [command for command in commands if command["trigger"] == trigger]
        body = command_body(team_id, trigger, url)
        if ours:
            command = await mm.api("PUT", f"/commands/{ours[0]['id']}", {**ours[0], **body})
        else:
            command = await mm.api("POST", "/commands", body)
    finally:
        await mm.aclose()
    print(f"/{trigger} in team {settings.form.team} -> {url} ({'updated' if ours else 'created'})")
    if env.get(TOKEN_KEY) != command["token"]:
        write_token(ROOT / ".env", command["token"])
        print(f"wrote {TOKEN_KEY} to .env: recreate our containers (docker compose -p takehome up -d)")
