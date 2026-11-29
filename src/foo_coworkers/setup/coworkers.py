"""Create or update every coworker's agent (the file templates and the ones made with /coworker),
then make the front door the plugin's default bot (``settings.coworkers.default_bot``)."""

from __future__ import annotations

from foo_coworkers import db
from foo_coworkers.coworkers.form import all_templates
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.provision import Provisioner
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.settings import get_settings
from foo_coworkers.setup.mcp import plugin_client, update_config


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
    default = settings.coworkers.default_bot
    async with await plugin_client() as client:
        await update_config(client, lambda config: {**config, "defaultBotName": default})
    print(f"default bot: {default}")
