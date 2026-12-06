"""Create or update one Agents-plugin agent per template and record its bot in
the registry. Idempotent: an agent is matched by its username (the template name), so a
second run updates it in place (``PUT /agents/:id`` is a full replace).

A coworker allowed only in named channels (``channels.access: allow``) also joins those
channels (and their teams), so the citation listener, which watches as the bot, sees its
channel replies. Coworkers usable everywhere don't join every channel.

Every coworker allowed only in named channels also serves our eval channel
(``settings.evals.test_channel``), so the agent evals reach each of them, and the front
door's hand-off to them, in one channel of ours.

A paused coworker is provisioned with no tools and instructions that only say it is
paused, so it tells people instead of answering. Pause and resume re-provision it."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

from foo_coworkers import prompts
from foo_coworkers.contracts import CoworkerConfig
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.coworkers.templates import AccessRule, Template

# llm.ChannelAccessLevel / llm.UserAccessLevel in the plugin (llm/configuration.go)
ACCESS_LEVEL = {"all": 0, "allow": 1, "block": 2, "none": 3}


@dataclass(frozen=True)
class Provisioned:
    name: str
    agent_id: str
    bot_user_id: str
    created: bool


def match_channels(names: tuple[str, ...], channels: list[dict[str, Any]]) -> list[str]:
    """Ids of the channels whose name matches any of ``names`` (globs allowed).
    Raises ValueError if a name matches nothing, so a typo can't silently open access."""
    ids: list[str] = []
    for pattern in names:
        matched = [channel["id"] for channel in channels if fnmatchcase(channel["name"], pattern)]
        if not matched:
            raise ValueError(f"no channel matches {pattern!r}")
        ids.extend(channel_id for channel_id in matched if channel_id not in ids)
    return ids


def served(rule: AccessRule, eval_channel: str) -> AccessRule:
    """The channels a coworker serves: its template's, plus our eval channel if it is
    allowed only in named channels."""
    if rule.access != "allow":
        return rule
    return AccessRule(rule.access, (*rule.names, eval_channel))


def channels_to_join(rule: AccessRule, channels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if rule.access != "allow":
        return []
    ids = match_channels(rule.names, channels)
    return [channel for channel in channels if channel["id"] in ids]


def where(rule: AccessRule) -> str:
    """Where a coworker can be used, as people read it (``find_coworker``)."""
    if rule.access == "allow":
        return ", ".join(f"~{name}" for name in rule.names)
    return {"all": "anywhere", "block": "anywhere except restricted channels", "none": "nowhere"}[rule.access]


def agent_body(
    template: Template,
    *,
    service_id: str,
    channel_ids: list[str],
    user_ids: list[str],
    owner_id: str,
    paused_by: str | None,
) -> dict[str, Any]:
    """The plugin's AgentRequestFields (api/api_agents.go) for a template."""
    instructions = (
        prompts.text_prompt("coworkers/paused")
        .compile(name=template.name, owner=template.owner, paused_by=paused_by)
        .strip()
        if paused_by
        else template.instructions
    )
    return {
        "username": template.name,
        "displayName": template.display_name,
        "serviceID": service_id,
        "model": template.model,
        "customInstructions": instructions,
        "channelAccessLevel": ACCESS_LEVEL[template.channels.access],
        "channelIDs": channel_ids,
        "userAccessLevel": ACCESS_LEVEL[template.users.access],
        "userIDs": user_ids,
        "teamIDs": [],
        "adminUserIDs": [owner_id],  # the owner can manage the agent
        "enabledMCPTools": [
            {"server_origin": url, "tool_name": tool}
            for url, tools in template.tools.items()
            for tool in tools
        ],
        "autoEnableNewMCPTools": False,
        "mcpDynamicToolLoading": False,
        "useServiceAccountAuth": False,  # tools run as the requesting user
        "disableTools": paused_by is not None,  # no tools at all, not even the plugin's own
        "enableVision": False,
        "maxToolTurns": template.max_tool_turns,
    }


class Provisioner:
    def __init__(
        self,
        mm: Mattermost,
        registry: DbCoworkerRegistry,
        channels: list[dict[str, Any]],
        services: dict[str, str],
        eval_channel: str,
    ) -> None:
        self.mm = mm
        self.registry = registry
        self.channels = channels
        self.services = services
        self.eval_channel = eval_channel

    @classmethod
    async def open(cls, mm: Mattermost, registry: DbCoworkerRegistry, eval_channel: str) -> Provisioner:
        teams = await mm.api("GET", "/teams")
        channels = [channel for team in teams for channel in await mm.all_channels(team["id"])]
        services = {service["name"]: service["id"] for service in await mm.plugin("GET", "/services")}
        return cls(mm, registry, channels, services, eval_channel)

    async def provision(self, template: Template) -> Provisioned:
        channels = served(template.channels, self.eval_channel)
        body = agent_body(
            template,
            service_id=self.services[template.service],
            channel_ids=self._channel_ids(channels),
            user_ids=[await self.mm.user_id(username) for username in template.users.names],
            owner_id=await self.mm.user_id(template.owner),
            paused_by=await self.registry.paused_by(template.name),
        )
        agents = await self.mm.plugin("GET", "/agents")
        existing = [agent for agent in agents if agent["name"] == template.name]
        if existing:
            agent = await self.mm.plugin("PUT", f"/agents/{existing[0]['id']}", body)
        else:
            agent = await self.mm.plugin("POST", "/agents", body)
        config = CoworkerConfig(
            name=template.name,
            bot_user_id=agent["botUserID"],
            owner=template.owner,
            scope=template.scope,
            display_name=template.display_name,
            routing=template.routing,
            where=where(template.channels),
        )
        await self.registry.upsert(config, agent_id=agent["id"])
        for channel in channels_to_join(channels, self.channels):
            await self.mm.add_to_channel(agent["botUserID"], channel["team_id"], channel["id"])
        return Provisioned(template.name, agent["id"], agent["botUserID"], created=not existing)

    def _channel_ids(self, rule: AccessRule) -> list[str]:
        return match_channels(rule.names, self.channels) if rule.names else []
