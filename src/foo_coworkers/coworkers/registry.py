"""The coworker registry in foo-db (schema ``coworkers``). Implements
``contracts.CoworkerRegistry``: the MCP servers look up a coworker's scope by the bot
user id the plugin sends in ``_meta`` (D-04)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from foo_coworkers.contracts import CoworkerConfig
from foo_coworkers.coworkers.templates import scope_from_dict, scope_to_dict
from foo_coworkers.db import fetch_rows, fetch_value

Conn = psycopg.Connection[tuple[object, ...]]


@dataclass(frozen=True)
class CoworkerRow:
    name: str
    bot_user_id: str
    owner: str
    scope: dict[str, Any]  # jsonb, as written by scope_to_dict


class DbCoworkerRegistry:
    def __init__(self, conn: Conn) -> None:
        self.conn = conn

    def by_bot_user_id(self, bot_user_id: str) -> CoworkerConfig:
        return self._one("bot_user_id", bot_user_id)

    def by_name(self, name: str) -> CoworkerConfig:
        return self._one("name", name)

    def _one(self, column: str, value: str) -> CoworkerConfig:
        query = f"select name, bot_user_id, owner, scope from coworkers.coworkers where {column} = %s"
        rows = fetch_rows(self.conn, CoworkerRow, query, (value,))  # column is one of two literals above
        if not rows:
            raise KeyError(f"no coworker with {column} {value!r}")
        row = rows[0]
        return CoworkerConfig(
            name=row.name, bot_user_id=row.bot_user_id, owner=row.owner, scope=scope_from_dict(row.scope)
        )

    def upsert(self, config: CoworkerConfig, *, agent_id: str) -> None:
        self.conn.execute(
            "insert into coworkers.coworkers (name, agent_id, bot_user_id, owner, scope)"
            " values (%s, %s, %s, %s, %s)"
            " on conflict (name) do update set agent_id = excluded.agent_id,"
            " bot_user_id = excluded.bot_user_id, owner = excluded.owner,"
            " scope = excluded.scope, updated_at = now()",
            (config.name, agent_id, config.bot_user_id, config.owner, Jsonb(scope_to_dict(config.scope))),
        )
        self.conn.commit()

    def claim_run(self, coworker: str, run_key: str, channel_id: str) -> bool:
        """True if this period's report still has to be posted (no row yet, or an
        earlier attempt failed before posting). The caller then posts and calls
        ``finish_run``."""
        self.conn.execute(
            "insert into coworkers.scheduled_runs (coworker, run_key, channel_id)"
            " values (%s, %s, %s) on conflict do nothing",
            (coworker, run_key, channel_id),
        )
        post_id = fetch_value(
            self.conn,
            "select post_id from coworkers.scheduled_runs where coworker = %s and run_key = %s",
            (coworker, run_key),
        )
        self.conn.commit()
        return post_id is None

    def finish_run(self, coworker: str, run_key: str, post_id: str) -> None:
        self.conn.execute(
            "update coworkers.scheduled_runs set post_id = %s where coworker = %s and run_key = %s",
            (post_id, coworker, run_key),
        )
        self.conn.commit()
