"""Create or update one Agents-plugin agent per template (D-03) and record its bot in
the registry. Idempotent: an agent is matched by its username (the template name), so a
second run updates it in place (``PUT /agents/:id`` is a full replace)."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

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
        matched = [c["id"] for c in channels if fnmatchcase(c["name"], pattern)]
        if not matched:
            raise ValueError(f"no channel matches {pattern!r}")
        ids.extend(i for i in matched if i not in ids)
    return ids


def agent_body(
    t: Template, *, service_id: str, channel_ids: list[str], user_ids: list[str], owner_id: str
) -> dict[str, Any]:
    """The plugin's AgentRequestFields (api/api_agents.go) for a template."""
    return {
        "username": t.name,
        "displayName": t.display_name,
        "serviceID": service_id,
        "model": t.model,
        "customInstructions": t.instructions,
        "channelAccessLevel": ACCESS_LEVEL[t.channels.access],
        "channelIDs": channel_ids,
        "userAccessLevel": ACCESS_LEVEL[t.users.access],
        "userIDs": user_ids,
        "teamIDs": [],
        "adminUserIDs": [owner_id],  # the owner can manage the agent (D-15)
        "enabledMCPTools": [
            {"server_origin": url, "tool_name": tool} for url, tools in t.tools.items() for tool in tools
        ],
        "autoEnableNewMCPTools": False,
        "mcpDynamicToolLoading": False,
        "useServiceAccountAuth": False,  # tools run as the requesting user (D-17)
        "disableTools": False,
        "enableVision": False,
        "maxToolTurns": t.max_tool_turns,
    }


class Provisioner:
    def __init__(self, mm: Mattermost, registry: DbCoworkerRegistry) -> None:
        self.mm = mm
        self.registry = registry
        teams = mm.api("GET", "/teams")
        self.channels = [c for team in teams for c in mm.all_channels(team["id"])]
        self.services = {s["name"]: s["id"] for s in mm.plugin("GET", "/services")}

    def provision(self, t: Template) -> Provisioned:
        body = agent_body(
            t,
            service_id=self.services[t.service],
            channel_ids=self._channel_ids(t.channels),
            user_ids=[self.mm.user_id(u) for u in t.users.names],
            owner_id=self.mm.user_id(t.owner),
        )
        existing = [a for a in self.mm.plugin("GET", "/agents") if a["name"] == t.name]
        if existing:
            agent = self.mm.plugin("PUT", f"/agents/{existing[0]['id']}", body)
        else:
            agent = self.mm.plugin("POST", "/agents", body)
        config = CoworkerConfig(name=t.name, bot_user_id=agent["botUserID"], owner=t.owner, scope=t.scope)
        self.registry.upsert(config, agent_id=agent["id"])
        return Provisioned(t.name, agent["id"], agent["botUserID"], created=not existing)

    def _channel_ids(self, rule: AccessRule) -> list[str]:
        return match_channels(rule.names, self.channels) if rule.names else []
