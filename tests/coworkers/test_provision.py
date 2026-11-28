from typing import Any

import pytest

from foo_coworkers.coworkers import templates
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.provision import Provisioner, agent_body, match_channels
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import Sessions
from foo_coworkers.settings import get_settings

TEMPLATES = get_settings().coworkers.templates_dir

CHANNELS = [
    {"id": "c1", "name": "payroll"},
    {"id": "c2", "name": "team-exec-staff"},
    {"id": "c3", "name": "team-exec-strategy"},
    {"id": "c4", "name": "help-it"},
]


def test_match_channels_expands_globs_without_duplicates() -> None:
    assert match_channels(("payroll", "team-exec-*", "team-exec-staff"), CHANNELS) == ["c1", "c2", "c3"]


def test_match_channels_refuses_a_name_that_matches_nothing() -> None:
    with pytest.raises(ValueError, match="hr"):
        match_channels(("payroll", "hr"), CHANNELS)


def test_agent_body_maps_template_to_plugin_fields() -> None:
    template = templates.load(TEMPLATES / "it-helpdesk.yaml")
    body = agent_body(template, service_id="svc", channel_ids=["c4"], user_ids=[], owner_id="u-owner")
    assert body["username"] == "it-helpdesk"
    assert body["channelAccessLevel"] == 1  # allow selected
    assert body["channelIDs"] == ["c4"]
    assert body["userAccessLevel"] == 0
    assert body["adminUserIDs"] == ["u-owner"]
    assert body["autoEnableNewMCPTools"] is False
    assert body["useServiceAccountAuth"] is False
    assert {
        "server_origin": "http://host.docker.internal:8790/knowledge/mcp",
        "tool_name": "search_knowledge",
    } in body["enabledMCPTools"]


class FakeMattermost(Mattermost):
    """The Mattermost and plugin routes the provisioner uses, in memory."""

    def __init__(self) -> None:
        self.agents: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str]] = []

    async def api(self, method: str, path: str, body: Any = None) -> Any:
        if path == "/teams":
            return [{"id": "t1"}]
        if path.startswith("/users/username/"):
            return {"id": "u-" + path.rsplit("/", 1)[1]}
        raise AssertionError(path)

    async def all_channels(self, team_id: str) -> list[dict[str, Any]]:
        return CHANNELS

    async def plugin(self, method: str, path: str, body: Any = None) -> Any:
        self.calls.append((method, path))
        if path == "/services":
            return [{"name": "OpenAI", "id": "svc"}]
        if (method, path) == ("GET", "/agents"):
            return self.agents
        if (method, path) == ("POST", "/agents"):
            agent = {**body, "id": "a1", "name": body["username"], "botUserID": "b1"}
            self.agents.append(agent)
            return agent
        if method == "PUT" and path == "/agents/a1":
            return {**body, "id": "a1", "name": body["username"], "botUserID": "b1"}
        raise AssertionError((method, path))


async def test_provision_creates_then_updates_and_records_the_bot(sessions: Sessions) -> None:
    mm = FakeMattermost()
    registry = DbCoworkerRegistry(sessions)
    template = templates.load(TEMPLATES / "it-helpdesk.yaml")
    first = await (await Provisioner.open(mm, registry)).provision(template)
    second = await (await Provisioner.open(mm, registry)).provision(template)
    assert (first.created, second.created) == (True, False)
    assert ("PUT", "/agents/a1") in mm.calls
    config = await registry.by_bot_user_id("b1")
    assert (config.name, config.owner, config.scope) == ("it-helpdesk", "luca.petrov", template.scope)
