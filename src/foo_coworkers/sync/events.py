"""The event queue in ``sync.events`` (D-09): record, claim per item, finish, retry,
fail and replay."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime

from foo_coworkers.db import fetch_rows, fetch_value
from foo_coworkers.knowledge.store import Conn
from foo_coworkers.settings import SyncSettings
from foo_coworkers.sync.webhooks import NewEvent


@dataclass(frozen=True)
class ItemKey:
    source: str
    item_type: str
    item_id: str


@dataclass(frozen=True)
class Claimed:
    """One item's pending events, locked by this worker until its transaction ends."""

    item: ItemKey
    event_ids: list[int]
    attempts: int  # the most tries any of them has had


@dataclass(frozen=True)
class EventRow:
    id: int
    attempts: int


def record(conn: Conn, events: list[NewEvent]) -> None:
    with conn.transaction(), conn.cursor() as cursor:
        cursor.executemany(
            "insert into sync.events (source, item_type, item_id, op) values (%s, %s, %s, %s)",
            [(event.source, event.item_type, event.item_id, event.op) for event in events],
        )


def claim(conn: Conn) -> Claimed | None:
    """Inside the caller's transaction: lock the item of the oldest due event and every
    pending event of that item, so they are handled once, together. Another worker skips
    locked rows; the advisory lock keeps two workers off the same item."""
    keys = fetch_rows(
        conn,
        ItemKey,
        "select source, item_type, item_id from sync.events"
        " where status = 'pending' and next_attempt_at <= now()"
        " order by received_at limit 1 for update skip locked",
    )
    if not keys:
        return None
    item = keys[0]
    lock_key = f"{item.source}|{item.item_type}|{item.item_id}"
    if not fetch_value(conn, "select pg_try_advisory_xact_lock(hashtextextended(%s, 0))", (lock_key,)):
        return None
    rows = fetch_rows(
        conn,
        EventRow,
        "select id, attempts from sync.events where status = 'pending' and next_attempt_at <= now()"
        " and source = %s and item_type = %s and item_id = %s for update skip locked",
        (item.source, item.item_type, item.item_id),
    )
    return Claimed(item, [row.id for row in rows], max(row.attempts for row in rows))


def finish(conn: Conn, claimed: Claimed) -> None:
    conn.execute(
        "update sync.events set status = 'done', processed_at = now() where id = any(%s)",
        (claimed.event_ids,),
    )


def backoff_seconds(attempts: int, settings: SyncSettings) -> float:
    """Exponential backoff with jitter: about base * 2^(attempts - 1)."""
    jitter = random.uniform(1 - settings.retry_jitter, 1 + settings.retry_jitter)
    return float(settings.retry_base_seconds * 2.0 ** (attempts - 1) * jitter)


def retry_or_fail(conn: Conn, claimed: Claimed, error: str, temporary: bool, settings: SyncSettings) -> str:
    """A temporary error waits and tries again, up to ``max_attempts``; a permanent one,
    or the last try, goes to the failed queue. Returns the new status."""
    attempts = claimed.attempts + 1
    status = "pending" if temporary and attempts < settings.max_attempts else "failed"
    conn.execute(
        "update sync.events set status = %s, attempts = %s, last_error = %s,"
        " next_attempt_at = now() + make_interval(secs => %s) where id = any(%s)",
        (
            status,
            attempts,
            error[: settings.error_chars],
            backoff_seconds(attempts, settings),
            claimed.event_ids,
        ),
    )
    return status


def replay(conn: Conn) -> int:
    """Move every failed event back to pending, to be tried again now."""
    with conn.transaction():
        moved = conn.execute(
            "update sync.events set status = 'pending', attempts = 0, next_attempt_at = now()"
            " where status = 'failed'"
        )
    return moved.rowcount


def cursor(conn: Conn, name: str) -> datetime | None:
    value: datetime | None = fetch_value(conn, "select value from sync.cursors where name = %s", (name,))
    return value


def set_cursor(conn: Conn, name: str, value: datetime) -> None:
    conn.execute(
        "insert into sync.cursors (name, value) values (%s, %s)"
        " on conflict (name) do update set value = excluded.value",
        (name, value),
    )
