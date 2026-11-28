"""The checks every tool call on our MCP servers goes through.

1. Trusted context (D-17, D-27): shared secret, ``X-Mattermost-UserID`` and the
   ``com.mattermost/*`` keys in ``_meta``. Missing or inconsistent → refuse.
2. The coworker, from ``bot_user_id`` through the registry (D-04). Unknown bot → refuse.
3. The conversation's own channel must not be on the denylist (D-05).
4. Results: inside the coworker's scope, not on the denylist, and readable by everyone
   who will see the reply (the audience rule, D-18).
5. One audit row per call (D-15): ok, refused or error.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from mcp.server.mcpserver.exceptions import ToolError

from foo_coworkers.contracts import (
    AccessChecker,
    AuditEntry,
    CallContext,
    ContextError,
    CoworkerConfig,
    CoworkerRegistry,
    OwnerClaim,
    SearchHit,
)
from foo_coworkers.denylist import Denylist

log = logging.getLogger(__name__)


class RefusedError(ToolError):
    """The call is refused. The message goes back to the model."""


class AuditLog(Protocol):
    def record(self, entry: AuditEntry) -> None: ...


class Directory(Protocol):
    def username(self, user_id: str) -> str: ...
    def channel_name(self, channel_id: str) -> str: ...


@dataclass
class Call:
    """One tool call in progress. Tools set ``detail`` and ``doc_ids`` for the audit row."""

    tool: str
    ctx: CallContext
    coworker: CoworkerConfig
    arguments: Mapping[str, Any]
    detail: str = ""
    doc_ids: list[str] = field(default_factory=list)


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
    ) -> None:
        self._secret = secret
        self._registry = registry
        self._access = access
        self._denylist = denylist
        self._directory = directory
        self._audit = audit

    @contextmanager
    def call(
        self,
        tool: str,
        headers: Mapping[str, str] | None,
        meta: Mapping[str, Any] | None,
        arguments: Mapping[str, Any],
    ) -> Iterator[Call]:
        """Check the context, yield the call, then write its audit row. Raise ``RefusedError``
        inside the block to refuse; any other exception is audited as an error."""
        ctx = self._context(tool, headers, meta)
        try:
            coworker = self._registry.by_bot_user_id(ctx.bot_user_id)
        except KeyError:
            self._record(tool, ctx, arguments, "refused", "unknown coworker bot")
            raise RefusedError("Refused: this agent is not a registered coworker.") from None
        call = Call(tool, ctx, coworker, arguments)
        try:
            self._check_channel(ctx)
            yield call
        except RefusedError as e:
            self._record(tool, ctx, arguments, "refused", str(e))
            raise
        except Exception as e:
            self._record(tool, ctx, arguments, "error", repr(e))
            raise
        self._record(tool, ctx, arguments, "ok", call.detail, tuple(call.doc_ids))

    def visible(self, call: Call, hits: list[SearchHit]) -> tuple[list[SearchHit], int]:
        """The hits this reply may use, and how many were held back for the audience.

        Hits outside the coworker's scope or on the denylist should never come back from
        the index; they are dropped here too and logged, not counted."""
        readers = self._access.readers(call.ctx)
        shown: list[SearchHit] = []
        held_back = 0
        for hit in hits:
            if not call.coworker.scope.allows(hit.source, hit.container) or self._denylist.blocks(
                hit.source, hit.container
            ):
                log.warning(
                    "dropped out-of-scope or denylisted hit %s for %s", hit.doc_id, call.coworker.name
                )
            elif self._access.all_can_read(readers, hit.visibility):
                shown.append(hit)
            else:
                held_back += 1
        return shown, held_back

    def visible_claims(self, call: Call, claims: list[OwnerClaim]) -> tuple[list[OwnerClaim], int]:
        """Each claim with only the evidence the whole audience may see (D-18), and how many
        evidence items were held back. A claim left with no evidence is dropped."""
        readers = self._access.readers(call.ctx)
        shown: list[OwnerClaim] = []
        held_back = 0
        for claim in claims:
            evidence = tuple(e for e in claim.evidence if self._access.all_can_read(readers, e.visibility))
            held_back += len(claim.evidence) - len(evidence)
            if evidence:
                shown.append(replace(claim, evidence=evidence))
        return shown, held_back

    def _context(
        self, tool: str, headers: Mapping[str, str] | None, meta: Mapping[str, Any] | None
    ) -> CallContext:
        try:
            return CallContext.from_request(
                headers or {}, meta, secret=self._secret, lookup_username=self._directory.username
            )
        except (ContextError, KeyError) as e:
            # No trusted context, so no audit row (AuditEntry needs one): log it instead.
            log.warning("refused %s: no trusted context: %r", tool, e)
            raise RefusedError("Refused: this call has no trusted Mattermost context.") from None

    def _check_channel(self, ctx: CallContext) -> None:
        if ctx.channel_type == "D":
            return  # a DM's name is the two user ids, never on the denylist
        try:
            name = self._directory.channel_name(ctx.channel_id)
        except KeyError:
            raise RefusedError("Refused: unknown channel.") from None
        if self._denylist.blocks("mattermost", name):
            raise RefusedError("Refused: AI tools may not be used in this channel (restricted).")

    def _record(
        self,
        tool: str,
        ctx: CallContext,
        arguments: Mapping[str, Any],
        outcome: Literal["ok", "refused", "error"],
        detail: str,
        doc_ids: tuple[str, ...] = (),
    ) -> None:
        self._audit.record(AuditEntry(tool, ctx, arguments, outcome, detail, doc_ids))


def audience_note(ctx: CallContext, held_back: int) -> str:
    """What to tell the model about results held back for this audience (D-18)."""
    if not held_back:
        return ""
    where = "public channel" if ctx.channel_type == "O" else "channel"
    return (
        f"{held_back} more result(s) exist that not everyone in this {where} can see, so they are "
        "not shown here. Tell the user to ask in a direct message with this assistant to see them."
    )
