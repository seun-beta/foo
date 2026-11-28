"""The audit log (D-15) and write keys (D-06, D-35) in foo-db's ``audit`` schema.

Each method uses its own short session, so an audit row is kept even when the tool call
it records fails and its own session rolls back."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from foo_coworkers.contracts import AuditEntry
from foo_coworkers.db import Sessions
from foo_coworkers.models import ToolCall, WriteKey

WriteClaim = tuple[Literal["new", "running", "done"], str | None]


class AuditStore:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def record(self, entry: AuditEntry) -> None:
        ctx = entry.ctx
        row = {
            "tool": entry.tool,
            "user_id": ctx.user_id,
            "username": ctx.username,
            "channel_id": ctx.channel_id,
            "channel_type": ctx.channel_type,
            "team_id": ctx.team_id,
            "bot_user_id": ctx.bot_user_id,
            "arguments": dict(entry.arguments),
            "outcome": entry.outcome,
            "detail": entry.detail,
            "result_doc_ids": list(entry.result_doc_ids),
        }
        async with self._sessions() as session, session.begin():
            await session.execute(insert(ToolCall).values(row))

    async def claim_write(self, key: str, tool: str, user_id: str) -> WriteClaim:
        """Claim ``key`` before running a write. ``("new", None)``: run it, then call
        ``finish_write``. ``("running", None)``: the same write is in progress elsewhere.
        ``("done", result)``: it already ran; return its result instead of repeating it."""
        claim = (
            pg_insert(WriteKey)
            .values(key=key, tool=tool, user_id=user_id)
            .on_conflict_do_nothing()
            .returning(WriteKey.key)
        )
        async with self._sessions() as session, session.begin():
            if await session.scalar(claim) is not None:
                return ("new", None)
            result = await session.scalar(select(WriteKey.result).where(WriteKey.key == key))
        if result is None:  # still running (or just released after a failure)
            return ("running", None)
        return ("done", result)

    async def finish_write(self, key: str, result: str) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(update(WriteKey).where(WriteKey.key == key).values(result=result))

    async def release_write(self, key: str) -> None:
        """Forget a claim whose write failed, so a retry can run it."""
        async with self._sessions() as session, session.begin():
            await session.execute(delete(WriteKey).where(WriteKey.key == key, WriteKey.result.is_(None)))
