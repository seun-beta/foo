"""The audit log (D-15) and write keys (D-06, D-35) in foo-db's ``audit`` schema."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb

from foo_coworkers.contracts import AuditEntry
from foo_coworkers.db import fetch_value

Connect = Callable[[], psycopg.Connection[tuple[object, ...]]]

WriteClaim = tuple[Literal["new", "running", "done"], str | None]


class AuditStore:
    """Opens a short connection per call, so it is safe to use from several threads."""

    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    def record(self, entry: AuditEntry) -> None:
        ctx = entry.ctx
        with self._connect() as conn:
            conn.execute(
                "insert into audit.tool_calls (tool, user_id, username, channel_id, channel_type, team_id,"
                " bot_user_id, arguments, outcome, detail, result_doc_ids)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    entry.tool,
                    ctx.user_id,
                    ctx.username,
                    ctx.channel_id,
                    ctx.channel_type,
                    ctx.team_id,
                    ctx.bot_user_id,
                    Jsonb(dict(entry.arguments)),
                    entry.outcome,
                    entry.detail,
                    list(entry.result_doc_ids),
                ),
            )

    def claim_write(self, key: str, tool: str, user_id: str) -> WriteClaim:
        """Claim ``key`` before running a write. ``("new", None)``: run it, then call
        ``finish_write``. ``("running", None)``: the same write is in progress elsewhere.
        ``("done", result)``: it already ran; return its result instead of repeating it."""
        with self._connect() as conn:
            inserted = fetch_value(
                conn,
                "insert into audit.write_keys (key, tool, user_id) values (%s, %s, %s)"
                " on conflict (key) do nothing returning key",
                (key, tool, user_id),
            )
            if inserted is not None:
                return ("new", None)
            result = fetch_value(conn, "select result from audit.write_keys where key = %s", (key,))
        if result is None:  # still running (or just released after a failure)
            return ("running", None)
        return ("done", str(result))

    def finish_write(self, key: str, result: str) -> None:
        with self._connect() as conn:
            conn.execute("update audit.write_keys set result = %s where key = %s", (result, key))

    def release_write(self, key: str) -> None:
        """Forget a claim whose write failed, so a retry can run it."""
        with self._connect() as conn:
            conn.execute("delete from audit.write_keys where key = %s and result is null", (key,))
