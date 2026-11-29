"""The shape of a seed prompt."""

from __future__ import annotations

from typing import TypedDict


class ChatMessage(TypedDict):
    role: str
    content: str


Seed = str | list[ChatMessage]  # a text prompt, or a chat prompt's messages
