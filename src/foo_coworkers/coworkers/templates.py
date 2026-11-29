"""Coworker templates: one YAML file per coworker in ``templates/`` (D-15, D-85).

A template holds everything needed to create the agent in the Agents plugin (name,
model, tool grants, channel and user access, and ``instructions_prompt``: the
Langfuse prompt holding its instructions, D-75) plus what only our code uses: the accountable
owner, the scope (contracts.Scope) and the ``routing`` line ``find_coworker`` shows (D-77).
A ``base_only`` template is not provisioned: it is only a starting point in ``/coworker``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from foo_coworkers import prompts
from foo_coworkers.contracts import Scope, Source
from foo_coworkers.settings import get_settings

Access = Literal["all", "allow", "block", "none"]
SOURCES: tuple[Source, ...] = ("bookstack", "redmine", "gitea", "mattermost")
ACCESS: tuple[Access, ...] = ("all", "allow", "block", "none")


@dataclass(frozen=True)
class AccessRule:
    """Who or where the agent may be used. ``names`` are channel names (globs allowed,
    e.g. ``team-exec-*``) or usernames; they are only used with ``allow`` and ``block``."""

    access: Access
    names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Template:
    name: str  # also the agent's bot username
    display_name: str
    owner: str
    service: str  # LLM service name in the Agents plugin: settings.coworkers.service
    model: str  # the template's own ``model``, else settings.coworkers.model (D-86)
    max_tool_turns: int
    instructions: str
    channels: AccessRule
    users: AccessRule
    tools: dict[str, tuple[str, ...]]  # plugin MCP server base URL -> tool names
    scope: Scope
    routing: str  # when to send someone to this coworker (D-77)
    base_only: bool = False  # only a starting point in /coworker, no bot of its own (D-85)


def load_all(directory: Path) -> list[Template]:
    return [load(path) for path in sorted(directory.glob("*.yaml"))]


def load(path: Path) -> Template:
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected a mapping")
    template = parse(data, prompts.text(str(data["instructions_prompt"])))
    if path.stem != template.name:
        raise ValueError(f"{path.name}: file name must match name {template.name!r}")
    return template


def parse(data: dict[str, Any], instructions: str) -> Template:
    return Template(
        name=str(data["name"]),
        display_name=str(data["display_name"]),
        owner=str(data["owner"]),
        service=get_settings().coworkers.service,
        model=str(data.get("model", get_settings().coworkers.model)),
        max_tool_turns=int(data["max_tool_turns"]),
        instructions=instructions.strip(),
        channels=_access_rule(data["channels"]),
        users=_access_rule(data["users"]),
        tools={str(url): tuple(str(tool) for tool in names) for url, names in data["tools"].items()},
        scope=scope_from_dict(data["scope"]),
        routing=" ".join(str(data["routing"]).split()),
        base_only=bool(data.get("base_only", False)),
    )


def _access_rule(data: dict[str, Any]) -> AccessRule:
    access = data["access"]
    if access not in ACCESS:
        raise ValueError(f"unknown access {access!r}")
    names = tuple(str(name) for name in data.get("names", ()))
    if access in ("allow", "block") and not names:
        raise ValueError(f"access {access!r} needs names")
    return AccessRule(access=access, names=names)


def scope_from_dict(data: dict[str, Any]) -> Scope:
    sources = frozenset(data["sources"])
    unknown = sources - set(SOURCES)
    if unknown:
        raise ValueError(f"unknown sources {sorted(unknown)}")
    return Scope(
        sources=cast(frozenset[Source], sources),
        spaces=frozenset(data.get("spaces", ())),
        projects=frozenset(data.get("projects", ())),
        repos=frozenset(data.get("repos", ())),
        channels=frozenset(data.get("channels", ())),
    )


def scope_to_dict(scope: Scope) -> dict[str, list[str]]:
    return {
        "sources": sorted(scope.sources),
        "spaces": sorted(scope.spaces),
        "projects": sorted(scope.projects),
        "repos": sorted(scope.repos),
        "channels": sorted(scope.channels),
    }
