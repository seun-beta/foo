"""The checks every tool call on our MCP servers goes through.

1. Trusted context (D-17, D-27): shared secret, ``X-Mattermost-UserID`` and the
   ``com.mattermost/*`` keys in ``_meta``. Missing or inconsistent → refuse.
2. The coworker, from ``bot_user_id`` through the registry (D-04). Unknown or paused (D-84) → refuse.
3. Rate limits and budgets for the requester and the coworker (D-59).
4. The conversation's own channel must not be on the denylist (D-05).
5. Results: what the requester may read (the index and the live checks apply their rights,
   D-17), inside the coworker's scope and not on the denylist; then screened for prompt
   injection and sensitive data (D-61, D-62), and their links recorded for the citation check
   (D-60). In a channel the requester decides what the channel sees: the plugin holds every
   result for their Share / Keep private before the bot replies (D-91, replacing D-18).
6. One audit row per call (D-15): ok, refused or error.

Each call with a trusted context is one ``tool`` span in the turn's Langfuse trace (D-73):
the arguments, the exact text the model got back, and refusals as warnings. Arguments are
added only after the channel check, so nothing asked in a restricted channel is traced.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from fastmcp.exceptions import ToolError

from foo_coworkers import messages
from foo_coworkers.contracts import (
    AuditEntry,
    CallContext,
    ContextError,
    CoworkerConfig,
    CoworkerRegistry,
    Evidence,
    OwnerClaim,
    SearchHit,
)
from foo_coworkers.denylist import Denylist
from foo_coworkers.observability import tracing

log = logging.getLogger(__name__)


class RefusedError(ToolError):
    """The call is refused. The message goes back to the model."""


class AuditLog(Protocol):
    async def record(self, entry: AuditEntry) -> None: ...


class Directory(Protocol):
    async def username(self, user_id: str) -> str: ...
    async def channel_name(self, channel_id: str) -> str: ...


class Limiter(Protocol):
    async def refusal(self, ctx: CallContext) -> str | None: ...


class Screen(Protocol):
    async def hits(self, hits: list[SearchHit]) -> list[SearchHit]: ...
    async def evidence(self, items: tuple[Evidence, ...]) -> tuple[Evidence, ...]: ...


class LinkLog(Protocol):
    async def record(
        self, *, tool: str, bot_user_id: str, user_id: str, channel_id: str, urls: list[str]
    ) -> None: ...


@dataclass(frozen=True)
class SecurityChecks:
    limiter: Limiter
    screen: Screen
    links: LinkLog


@dataclass
class Call:
    """One tool call in progress. Tools set ``detail`` and ``doc_ids`` for the audit row.
    ``links`` are the links returned to the requester, for the citation check (D-60): the
    guard adds every result it lets through; a tool adds links it makes itself.
    ``output`` is what the tool returns to the model, set with ``reply``."""

    tool: str
    ctx: CallContext
    coworker: CoworkerConfig
    arguments: Mapping[str, Any]
    detail: str = ""
    doc_ids: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    output: str = ""

    def reply(self, output: str) -> str:
        self.output = output
        return output


class Guard:
    def __init__(
        self,
        *,
        secret: str,
        registry: CoworkerRegistry,
        denylist: Denylist,
        directory: Directory,
        audit: AuditLog,
        security: SecurityChecks,
    ) -> None:
        self._secret = secret
        self._registry = registry
        self._denylist = denylist
        self._directory = directory
        self._audit = audit
        self._security = security

    @asynccontextmanager
    async def call(
        self,
        tool: str,
        headers: Mapping[str, str] | None,
        meta: Mapping[str, Any] | None,
        arguments: Mapping[str, Any],
    ) -> AsyncIterator[Call]:
        """Check the context, yield the call, then write its audit row. Raise ``RefusedError``
        inside the block to refuse; any other exception is audited as an error."""
        ctx = await self._context(tool, headers, meta)
        try:
            coworker = await self._registry.by_bot_user_id(ctx.bot_user_id)
        except KeyError:
            await self._record(tool, ctx, arguments, "refused", "unknown coworker bot")
            raise RefusedError(messages.UNKNOWN_COWORKER) from None
        if coworker.paused:
            await self._record(tool, ctx, arguments, "refused", "coworker paused")
            raise RefusedError(messages.PAUSED.format(name=coworker.name))
        call = Call(tool, ctx, coworker, arguments)
        with tracing.span(
            tool,
            ctx=ctx,
            tags=[coworker.name],
            as_type="tool",
            input=dict(arguments),
            metadata={"coworker": coworker.name},
        ) as span:
            try:
                await self._check_limits(ctx)
                await self._check_channel(ctx)
                yield call
            except RefusedError as error:
                span.update(level="WARNING", status_message=str(error))
                await self._record(tool, ctx, arguments, "refused", str(error))
                raise
            except Exception as error:
                await self._record(tool, ctx, arguments, "error", repr(error))
                raise
            span.update(output=call.output, metadata={"detail": call.detail, "doc_ids": call.doc_ids})
        await self._record(tool, ctx, arguments, "ok", call.detail, tuple(call.doc_ids))
        await self._security.links.record(
            tool=tool,
            bot_user_id=ctx.bot_user_id,
            user_id=ctx.user_id,
            channel_id=ctx.channel_id,
            urls=call.links,
        )

    async def visible(self, call: Call, hits: list[SearchHit]) -> list[SearchHit]:
        """The hits this reply may use, screened.

        Hits outside the coworker's scope or on the denylist should never come back from
        the index; they are dropped here too and logged. A hit the screen flags keeps its
        citation, with its title and text replaced by a note (D-61, D-62)."""
        shown: list[SearchHit] = []
        dropped: list[str] = []
        with tracing.span("filter-scope", as_type="guardrail", input=[hit.doc_id for hit in hits]) as span:
            for hit in hits:
                if call.coworker.scope.allows(hit.source, hit.container) and not self._denylist.blocks(
                    hit.source, hit.container
                ):
                    shown.append(hit)
                else:
                    log.warning(
                        "dropped out-of-scope or denylisted hit %s for %s", hit.doc_id, call.coworker.name
                    )
                    dropped.append(hit.doc_id)
            span.update(output={"shown": [hit.doc_id for hit in shown], "dropped": dropped})
        screened = await self._security.screen.hits(shown)
        call.links += [hit.url for hit in screened]
        return screened

    async def visible_claims(self, call: Call, claims: list[OwnerClaim]) -> list[OwnerClaim]:
        """Each claim with its evidence screened like search results (D-61, D-62). The graph
        already left out evidence the requester can't read."""
        everything = tuple(item for claim in claims for item in claim.evidence)
        screened = iter(await self._security.screen.evidence(everything))
        shown = [replace(claim, evidence=tuple(next(screened) for _ in claim.evidence)) for claim in claims]
        call.links += [item.url for claim in claims for item in claim.evidence]
        return shown

    async def _context(
        self, tool: str, headers: Mapping[str, str] | None, meta: Mapping[str, Any] | None
    ) -> CallContext:
        try:
            return await CallContext.from_request(
                headers or {}, meta, secret=self._secret, lookup_username=self._directory.username
            )
        except (ContextError, KeyError) as error:
            # No trusted context, so no audit row (AuditEntry needs one): log it instead.
            log.warning("refused %s: no trusted context: %r", tool, error)
            raise RefusedError(messages.NO_TRUSTED_CONTEXT) from None

    async def _check_limits(self, ctx: CallContext) -> None:
        refusal = await self._security.limiter.refusal(ctx)
        if refusal is not None:
            raise RefusedError(refusal)

    async def _check_channel(self, ctx: CallContext) -> None:
        if ctx.channel_type == "D":
            return  # a DM's name is the two user ids, never on the denylist
        try:
            name = await self._directory.channel_name(ctx.channel_id)
        except KeyError:
            raise RefusedError(messages.UNKNOWN_CHANNEL) from None
        if self._denylist.blocks("mattermost", name):
            raise RefusedError(messages.RESTRICTED_CHANNEL)

    async def _record(
        self,
        tool: str,
        ctx: CallContext,
        arguments: Mapping[str, Any],
        outcome: Literal["ok", "refused", "error"],
        detail: str,
        doc_ids: tuple[str, ...] = (),
    ) -> None:
        await self._audit.record(AuditEntry(tool, ctx, arguments, outcome, detail, doc_ids))
