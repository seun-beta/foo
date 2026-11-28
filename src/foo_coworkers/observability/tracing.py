"""Tracing for our Python services into the self-hosted Langfuse (D-23, D-41).

    from foo_coworkers.observability import tracing

    with tracing.span("search_knowledge", ctx=ctx, as_type="tool", input=args) as span:
        hits = ...
        span.update(output=[hit.doc_id for hit in hits])

``ctx`` sets the trace's user (the requester's username) and session (the channel id),
so Langfuse can group a coworker's runs per person and per conversation. Spans nest:
a span opened inside another becomes its child. The SDK flushes in the background and
at exit; short-lived CLIs that must see their trace straight away call ``flush()``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Literal

from langfuse import Langfuse, propagate_attributes

from foo_coworkers.contracts import CallContext
from foo_coworkers.settings import get_settings

SpanType = Literal["span", "tool", "retriever", "agent", "chain", "evaluator"]


@lru_cache(maxsize=1)
def client() -> Langfuse:
    settings = get_settings()
    return Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        base_url=settings.langfuse_url,
    )


@contextmanager
def span(
    name: str,
    *,
    ctx: CallContext | None = None,
    as_type: SpanType = "span",
    input: Any = None,
    metadata: dict[str, Any] | None = None,
) -> Iterator[Any]:
    """Open a Langfuse observation; yields it so the caller can ``update(output=...)``."""
    with client().start_as_current_observation(
        name=name, as_type=as_type, input=input, metadata=metadata
    ) as observation:
        if ctx is None:
            yield observation
        else:
            with propagate_attributes(
                user_id=ctx.username,
                session_id=ctx.channel_id,
                metadata={"bot_user_id": ctx.bot_user_id, "channel_type": ctx.channel_type},
            ):
                yield observation


def flush() -> None:
    client().flush()
