"""Tracing into the self-hosted Langfuse (D-23, D-41, D-73).

    from foo_coworkers.observability import tracing

    with tracing.span("search_knowledge", ctx=ctx, tags=[coworker], as_type="tool", input=args) as span:
        hits = ...
        span.update(output=[hit.doc_id for hit in hits])

One trace per coworker turn. The Agents plugin starts it (its LLM calls reach Langfuse
through the OTel collector) and our plugin patch sends its trace context in each tool
call's ``_meta``. fastmcp (``propagation_only``, set in ``app.py``) makes that context
current for the tool call and opens no span of its own, so the guard's ``tool`` span is a
child of the plugin's "mcp call tool" span and the spans opened here nest under it.
``span`` claims that remote trace in the baggage, so Langfuse keeps the plugin's
"agent run" as the turn's only root instead of making each tool call a root too.
Only the agent's path is traced (D-73): no spans for sync, crawls, scheduled reports or
the citation check.

``ctx`` sets the trace's user to the requester's Mattermost id, the id the plugin's spans
carry too, and adds the username, channel and bot as metadata; ``tags`` are set on the
trace (the coworker's name, so traces can be filtered per coworker). Spans nest: a span
opened inside another becomes its child. Everything sent goes through ``masked`` first,
so a credential written in a question or a document never reaches Langfuse.

The SDK flushes in the background; ``shutdown`` at process exit sends what's left, and
short-lived CLIs that must see their trace straight away call ``flush()``.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Literal

from langfuse import Langfuse, propagate_attributes
from langfuse._client.propagation import LANGFUSE_TRACE_ID_BAGGAGE_KEY
from opentelemetry import baggage, trace
from opentelemetry import context as otel_context

from foo_coworkers.contracts import CallContext, OwnerClaim, SearchHit
from foo_coworkers.credentials import redact
from foo_coworkers.settings import get_settings

SpanType = Literal["span", "generation", "tool", "retriever", "agent", "chain", "evaluator", "guardrail"]


def masked(data: Any, replacement: str) -> Any:
    """``data`` with every credential in its strings replaced, at any depth."""
    if isinstance(data, str):
        return redact(data, replacement)
    if isinstance(data, Mapping):
        return {key: masked(value, replacement) for key, value in data.items()}
    if isinstance(data, list | tuple):
        return [masked(item, replacement) for item in data]
    return data


@lru_cache(maxsize=1)
def client() -> Langfuse:
    settings = get_settings()
    replacement = settings.tracing.redacted

    def mask(*, data: Any, **_: Any) -> Any:
        return masked(data, replacement)

    return Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        base_url=settings.langfuse_url,
        tracing_enabled=settings.tracing.enabled,
        environment=settings.tracing.environment,
        mask=mask,
    )


@contextmanager
def span(
    name: str,
    *,
    ctx: CallContext | None = None,
    tags: Sequence[str] = (),
    as_type: SpanType = "span",
    input: Any = None,
    metadata: dict[str, Any] | None = None,
) -> Iterator[Any]:
    """Open a Langfuse observation; yields it so the caller can ``update(output=...)``."""
    with (
        _joined_remote_trace(),
        client().start_as_current_observation(
            name=name, as_type=as_type, input=input, metadata=metadata
        ) as observation,
        propagate_attributes(
            user_id=ctx.user_id if ctx else None,
            tags=list(tags) or None,
            metadata=_context_metadata(ctx) if ctx else None,
        ),
    ):
        yield observation


@contextmanager
def _joined_remote_trace() -> Iterator[None]:
    """When the current span came from another process (the plugin's "mcp call tool"),
    claim its trace in the baggage, the way the SDK does for its own roots, so the span
    opened here stays a child: without it the SDK marks it as another app root and the
    turn lists as one trace per tool call. The baggage key is an SDK internal, imported so
    that a rename fails at import."""
    parent = trace.get_current_span().get_span_context()
    if not parent.is_remote:
        yield
        return
    claimed = baggage.set_baggage(LANGFUSE_TRACE_ID_BAGGAGE_KEY, trace.format_trace_id(parent.trace_id))
    token = otel_context.attach(claimed)
    try:
        yield
    finally:
        otel_context.detach(token)


def _context_metadata(ctx: CallContext) -> dict[str, str]:
    return {
        "username": ctx.username,
        "channel_id": ctx.channel_id,
        "channel_type": ctx.channel_type,
        "bot_user_id": ctx.bot_user_id,
    }


def hit_view(hit: SearchHit) -> dict[str, Any]:
    """A search result as a retriever span shows it: what ranked where, and why."""
    return {
        "doc_id": hit.doc_id,
        "title": hit.title,
        "score": round(hit.score, 4),
        "stale": hit.stale,
        "conflicts_with": list(hit.conflicts_with),
    }


def claim_view(claim: OwnerClaim) -> dict[str, Any]:
    return {
        "who": claim.who,
        "confidence": round(claim.confidence, 3),
        "stale": claim.stale,
        "evidence": [item.url for item in claim.evidence],
    }


def flush() -> None:
    client().flush()


def shutdown() -> None:
    client().shutdown()
