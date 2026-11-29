"""LLM prompts from Langfuse prompt management (D-75), by the ``settings.prompts.label`` label:
``coworkers/<name>``, ``mcp/<server>/instructions``, ``mcp/<server>/<tool>`` and the chat prompt
``security/classifier``. A missing prompt is an error; ``setup prompts`` seeds a fresh Langfuse."""

from __future__ import annotations

from langfuse.model import ChatPromptClient, TextPromptClient

from foo_coworkers.observability import tracing
from foo_coworkers.settings import get_settings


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
    return text_prompt(name).prompt.strip()
