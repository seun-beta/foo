"""Text the models read, kept in files under ``prompts/`` (D-54).

- ``prompts/mcp/<server>.yaml``: an MCP server's instructions and one description per tool;
- ``prompts/messages.yaml``: refusals, the audience note and other text in tool results;
- ``prompts/coworkers/<name>.md``: each coworker's instructions (named by its template);
- ``prompts/evals/judge.md`` and ``judge_user.md``: the eval judge's system prompt and
  user-message layout.

Each file is read once, when the module that uses it is imported, so a missing file or
key stops the program at start-up.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import yaml

from foo_coworkers.settings import ROOT

PROMPTS = ROOT / "prompts"


@dataclass(frozen=True)
class ServerPrompts:
    instructions: str
    tools: dict[str, str]  # tool name -> description


@dataclass(frozen=True)
class Messages:
    """``prompts/messages.yaml``; placeholders in braces are filled with ``str.format``."""

    unknown_coworker: str
    no_trusted_context: str
    unknown_channel: str
    restricted_channel: str
    audience_note: str
    audience_where: dict[str, str]  # channel type -> how to name it in audience_note
    no_document: str
    no_owner: str
    ticket_project_out_of_scope: str
    ticket_project_restricted: str
    ticket_in_progress: str
    ticket_already_filed: str
    ticket_refused_by_redmine: str
    redmine_said: str
    ticket: str
    ticket_filed: str
    stale_report_none: str
    stale_report_intro: str
    stale_report_table: str
    stale_report_row: str
    stale_report_unknown_owner: str


def read(name: str) -> str:
    """A text file under ``prompts/``, without the line break at its end."""
    return (PROMPTS / name).read_text().strip()


def read_yaml(name: str) -> dict[str, Any]:
    data = yaml.safe_load((PROMPTS / name).read_text())
    if not isinstance(data, dict):
        raise ValueError(f"prompts/{name}: expected a mapping")
    return data


def server_prompts(name: str) -> ServerPrompts:
    data = read_yaml(f"mcp/{name}.yaml")
    return ServerPrompts(
        instructions=str(data["instructions"]),
        tools={str(tool): str(description) for tool, description in data["tools"].items()},
    )


MESSAGES = Messages(**read_yaml("messages.yaml"))
