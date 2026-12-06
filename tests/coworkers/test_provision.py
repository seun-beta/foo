from typing import Any

import pytest

from foo_coworkers.coworkers import templates
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.provision import (
    Provisioner,
    agent_body,
    channels_to_join,
    match_channels,
    served,
    where,
)
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import Sessions
from foo_coworkers.settings import get_settings

TEMPLATES = get_settings().coworkers.templates_dir

CHANNELS = [
    {"id": "c1", "name": "payroll", "team_id": "t1"},
    {"id": "c2", "name": "team-exec-staff", "team_id": "t1"},
    {"id": "c3", "name": "team-exec-strategy", "team_id": "t1"},
    {"id": "c4", "name": "help-it", "team_id": "t1"},
    {"id": "c5", "name": "coworker-demo", "team_id": "t1"},
]


def test_match_channels_expands_globs_without_duplicates() -> None:
    assert match_channels(("payroll", "team-exec-*", "team-exec-staff"), CHANNELS) == ["c1", "c2", "c3"]


def test_match_channels_refuses_a_name_that_matches_nothing() -> None:
    with pytest.raises(ValueError, match="hr"):
        match_channels(("payroll", "hr"), CHANNELS)


def test_only_a_coworker_allowed_in_named_channels_joins_them_and_the_eval_channel() -> None:
    joins = {
        path.stem: [
            channel["id"]
            for channel in channels_to_join(served(templates.load(path).channels, "coworker-demo"), CHANNELS)
        ]
        for path in (TEMPLATES / "it-helpdesk.yaml", TEMPLATES / "assistant.yaml")
    }
    assert joins == {"it-helpdesk": ["c4", "c5"], "assistant": []}  # allow [help-it]; block [payroll, ...]


def test_where_says_where_a_coworker_can_be_used() -> None:
    assert where(templates.AccessRule("allow", ("help-it", "team-eng-*"))) == "~help-it, ~team-eng-*"
    assert where(templates.AccessRule("block", ("payroll",))) == "anywhere except restricted channels"
    assert where(templates.AccessRule("all")) == "anywhere"


def test_agent_body_maps_template_to_plugin_fields() -> None:
    template = templates.load(TEMPLATES / "it-helpdesk.yaml")
    body = agent_body(
        template, service_id="svc", channel_ids=["c4"], user_ids=[], owner_id="u-owner", paused_by=None
    )
    assert body["username"] == "it-helpdesk"
    assert (body["customInstructions"], body["disableTools"]) == (template.instructions, False)
    assert body["channelAccessLevel"] == 1  # allow selected
    assert body["channelIDs"] == ["c4"]
    assert body["userAccessLevel"] == 0
    assert body["adminUserIDs"] == ["u-owner"]
    assert body["autoEnableNewMCPTools"] is False
    assert body["useServiceAccountAuth"] is False
    assert {
        "server_origin": "http://app:8790/knowledge/mcp",
        "tool_name": "search_knowledge",
    } in body["enabledMCPTools"]


class FakeMattermost(Mattermost):
    def __init__(self) -> None:
        self.agents: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str]] = []
        self.agents_put: list[dict[str, Any]] = []

    async def api(self, method: str, path: str, body: Any = None) -> Any:
        if path == "/teams":
            return [{"id": "t1"}]
        if path.startswith("/users/username/"):
            return {"id": "u-" + path.rsplit("/", 1)[1]}
        if method == "POST" and path.endswith("/members"):
            self.calls.append((method, path))
            return {}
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
            self.agents_put.append(body)
            return {**body, "id": "a1", "name": body["username"], "botUserID": "b1"}
        raise AssertionError((method, path))


async def test_provision_creates_then_updates_and_records_the_bot(sessions: Sessions) -> None:
    mm = FakeMattermost()
    registry = DbCoworkerRegistry(sessions)
    template = templates.load(TEMPLATES / "it-helpdesk.yaml")
    first = await (await Provisioner.open(mm, registry, "coworker-demo")).provision(template)
    second = await (await Provisioner.open(mm, registry, "coworker-demo")).provision(template)
    assert (first.created, second.created) == (True, False)
    assert ("PUT", "/agents/a1") in mm.calls
    assert mm.calls.count(("POST", "/channels/c4/members")) == 2  # joins help-it on every run
    assert mm.calls.count(("POST", "/channels/c5/members")) == 2  # and the eval channel
    assert ("POST", "/teams/t1/members") in mm.calls
    config = await registry.by_bot_user_id("b1")
    assert (config.name, config.owner, config.scope) == ("it-helpdesk", "luca.petrov", template.scope)
    assert (config.display_name, config.routing, config.where) == (
        "IT Helpdesk",
        template.routing,
        "~help-it",
    )


async def test_a_paused_coworker_only_says_it_is_paused(sessions: Sessions) -> None:
    mm = FakeMattermost()
    registry = DbCoworkerRegistry(sessions)
    template = templates.load(TEMPLATES / "it-helpdesk.yaml")
    await (await Provisioner.open(mm, registry, "coworker-demo")).provision(template)
    await registry.set_paused_by("it-helpdesk", "admin")
    await (await Provisioner.open(mm, registry, "coworker-demo")).provision(template)
    body = mm.agents_put[-1]
    assert body["disableTools"] is True
    assert body["customInstructions"].endswith(
        "\"@it-helpdesk is paused: it won't answer questions or use any tools until it's turned back "
        "on. @admin paused it. Its owner @luca.petrov or a system admin can turn it back on with "
        '`/coworker resume it-helpdesk`. Until then, ask another coworker for help."'
    )
    assert (await registry.by_name("it-helpdesk")).paused_by == "admin"  # provisioning again keeps it
