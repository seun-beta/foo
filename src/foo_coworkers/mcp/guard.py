"""The checks every tool call on our MCP servers goes through.

1. Trusted context (D-17, D-27): shared secret, ``X-Mattermost-UserID`` and the
   ``com.mattermost/*`` keys in ``_meta``. Missing or inconsistent → refuse.
2. The coworker, from ``bot_user_id`` through the registry (D-04). Unknown bot → refuse.
3. Rate limits and budgets for the requester and the coworker (D-59).
4. The conversation's own channel must not be on the denylist (D-05).
5. Results: inside the coworker's scope, not on the denylist, and readable by everyone
   who will see the reply (the audience rule, D-18); then screened for prompt injection
   and sensitive data (D-61, D-62), and their links recorded for the citation check (D-60).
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

from foo_coworkers.contracts import (
    AccessChecker,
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
from foo_coworkers.prompts import MESSAGES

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
    """The security layer's hooks in the guard (WS-7, ``foo_coworkers.security.build``)."""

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
        """Record the tool's result for the trace and return it."""
        self.output = output
        return output


class Guard:
    def __init__(
        self,
        *,
        secret: str,
        registry: CoworkerRegistry,
        access: AccessChecker,
        denylist: Denylist,
        directory: Directory,
        audit: AuditLog,
        security: SecurityChecks,
    ) -> None:
        self._secret = secret
        self._registry = registry
        self._access = access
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
            raise RefusedError(MESSAGES.unknown_coworker) from None
        call = Call(tool, ctx, coworker, arguments)
        with tracing.span(
            tool, ctx=ctx, tags=[coworker.name], as_type="tool", metadata={"coworker": coworker.name}
        ) as span:
            try:
                await self._check_limits(ctx)
                await self._check_channel(ctx)
                span.update(input=dict(arguments))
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

    async def visible(self, call: Call, hits: list[SearchHit]) -> tuple[list[SearchHit], int]:
        """The hits this reply may use, screened, and how many were held back for the audience.

        Hits outside the coworker's scope or on the denylist should never come back from
        the index; they are dropped here too and logged, not counted. A hit the screen flags
        keeps its citation, with its title and text replaced by a note (D-61, D-62)."""
        readers = await self._access.readers(call.ctx)
        shown: list[SearchHit] = []
        held_back: list[str] = []
        dropped: list[str] = []
        with tracing.span("filter-audience", as_type="guardrail", input=[hit.doc_id for hit in hits]) as span:
            for hit in hits:
                if not call.coworker.scope.allows(hit.source, hit.container) or self._denylist.blocks(
                    hit.source, hit.container
                ):
                    log.warning(
                        "dropped out-of-scope or denylisted hit %s for %s", hit.doc_id, call.coworker.name
                    )
                    dropped.append(hit.doc_id)
                elif await self._access.all_can_read(readers, hit.visibility):
                    shown.append(hit)
                else:
                    held_back.append(hit.doc_id)
            span.update(
                output={"shown": [hit.doc_id for hit in shown], "held_back": held_back, "dropped": dropped},
                metadata={"readers": len(readers)},
            )
        screened = await self._security.screen.hits(shown)
        call.links += [hit.url for hit in screened]
        return screened, len(held_back)

    async def visible_claims(self, call: Call, claims: list[OwnerClaim]) -> tuple[list[OwnerClaim], int]:
        """Each claim with only the evidence the whole audience may see (D-18), and how many
        evidence items were held back. A claim left with no evidence is dropped. Evidence
        details are screened like search results (D-61, D-62)."""
        readers = await self._access.readers(call.ctx)
        kept: list[OwnerClaim] = []
        held_back = 0
        with tracing.span(
            "filter-audience",
            as_type="guardrail",
            input={claim.who: [item.url for item in claim.evidence] for claim in claims},
        ) as span:
            for claim in claims:
                evidence = tuple(
                    [
                        item
                        for item in claim.evidence
                        if await self._access.all_can_read(readers, item.visibility)
                    ]
                )
                held_back += len(claim.evidence) - len(evidence)
                if evidence:
                    kept.append(replace(claim, evidence=evidence))
            span.update(
                output={
                    "shown": {claim.who: [item.url for item in claim.evidence] for claim in kept},
                    "held_back": held_back,
                },
                metadata={"readers": len(readers)},
            )
        # One screening pass over every claim's evidence, then back into its claims in order.
        everything = tuple(item for claim in kept for item in claim.evidence)
        screened = iter(await self._security.screen.evidence(everything))
        shown = [replace(claim, evidence=tuple(next(screened) for _ in claim.evidence)) for claim in kept]
        call.links += [item.url for claim in kept for item in claim.evidence]
        return shown, held_back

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
            raise RefusedError(MESSAGES.no_trusted_context) from None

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
            raise RefusedError(MESSAGES.unknown_channel) from None
        if self._denylist.blocks("mattermost", name):
            raise RefusedError(MESSAGES.restricted_channel)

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


def audience_note(ctx: CallContext, held_back: int) -> str:
    """What to tell the model about results held back for this audience (D-18)."""
    if not held_back:
        return ""
    where = MESSAGES.audience_where[ctx.channel_type]
    return MESSAGES.audience_note.format(held_back=held_back, where=where)
