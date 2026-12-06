"""Create our eval channels, create or update every coworker's agent (the file templates and
the ones made with /coworker), then make the front door the plugin's default bot
(``settings.coworkers.default_bot``: the one with HandOff) and let the plugin render the
links in replies."""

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
        evals = settings.evals
        team_id = await mm.team_id(evals.demo_team)
        await mm.ensure_channel(team_id, evals.test_channel, "Coworker demo")
        await mm.ensure_channel(team_id, evals.closed_channel, "Coworker demo (closed)")
        provisioner = await Provisioner.open(mm, DbCoworkerRegistry(sessions), evals.test_channel)
        for template in await all_templates(settings, sessions):
            done = await provisioner.provision(template)
            action = "created" if done.created else "updated"
            print(f"{action} {done.name}: agent {done.agent_id}, bot {done.bot_user_id}")
    finally:
        await mm.aclose()
        await engine.dispose()
    default = settings.coworkers.default_bot
    # allowUnsafeLinks is "Render AI-generated links": off, every link in a reply is plain text.
    # The citation listener flags links outside our systems that nobody in the thread wrote.
    plugin = {"defaultBotName": default, "allowUnsafeLinks": True}
    async with await plugin_client() as client:
        await update_config(client, lambda config: {**config, **plugin})
    print(f"default bot: {default}; links in replies are clickable")
