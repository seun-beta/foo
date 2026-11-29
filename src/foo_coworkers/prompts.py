"""The text models read, from two places.

**LLM prompts: Langfuse prompt management (D-75).** Edited and versioned in Langfuse;
our code reads the version with the ``settings.prompts.label`` label. Names:

- ``coworkers/<name>``: each coworker's instructions (a template's ``instructions_prompt``),
  sent to the Agents plugin when the coworker is provisioned;
- ``mcp/<server>/instructions`` and ``mcp/<server>/<tool>``: an MCP server's instructions
  and its tools' descriptions, read when the server is built (app start-up);
- ``security/classifier``: a chat prompt (system + user, with ``{{variables}}``), linked to
  the generation that used it in the trace.

The eval judge's prompt is in its Langfuse LLM-as-judge evaluator ``judge`` (D-74).

``scripts/seed_prompts.py`` creates each one in a fresh Langfuse from ``foo_coworkers.llm_prompts``
(Python, so a prompt can be built with f-strings or Jinja).
A prompt missing from Langfuse is an error: there is no local fallback.

**Texts built into tool results and replies: files under ``prompts/`` (D-54).**
``messages.yaml`` (refusals, the audience note, ...), ``knowledge.yaml``,
``security/messages.yaml`` and ``coworkers/form.yaml``; placeholders in braces are filled
with ``str.format``. Each is read when the module that uses it is imported.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import yaml
from langfuse.model import ChatPromptClient, TextPromptClient

from foo_coworkers.observability import tracing
from foo_coworkers.settings import ROOT, get_settings

PROMPTS = ROOT / "prompts"


def text_prompt(name: str) -> TextPromptClient:
    settings = get_settings().prompts
    return tracing.client().get_prompt(
        name, label=settings.label, type="text", cache_ttl_seconds=settings.cache_seconds
    )


def chat_prompt(name: str) -> ChatPromptClient:
    settings = get_settings().prompts
    return tracing.client().get_prompt(
        name, label=settings.label, type="chat", cache_ttl_seconds=settings.cache_seconds
    )


def text(name: str) -> str:
    """The text of the Langfuse text prompt ``name``."""
    return text_prompt(name).prompt.strip()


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


def read_yaml(name: str) -> dict[str, Any]:
    data = yaml.safe_load((PROMPTS / name).read_text())
    if not isinstance(data, dict):
        raise ValueError(f"prompts/{name}: expected a mapping")
    return data


MESSAGES = Messages(**read_yaml("messages.yaml"))
