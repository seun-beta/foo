"""The event queue on a throwaway, migrated foo-db database."""

from dataclasses import dataclass
from typing import Any

import psycopg
import pytest

from foo_coworkers.db import fetch_rows, migrate
from foo_coworkers.settings import get_settings
from foo_coworkers.sync import events
from foo_coworkers.sync.webhooks import NewEvent

Conn = psycopg.Connection[Any]
PAGE = NewEvent("bookstack", "page", "58", "page_update")
ISSUE = NewEvent("redmine", "issue", "653", "issue.created")


@pytest.fixture
def db(scratch_db: Conn) -> Conn:
    scratch_db.autocommit = True
    migrate(scratch_db)
    return scratch_db


@dataclass(frozen=True)
class Status:
    item_id: str
    status: str
    attempts: int


def statuses(db: Conn) -> list[tuple[str, str, int]]:
    rows = fetch_rows(db, Status, "select item_id, status, attempts from sync.events order by id")
    return [(row.item_id, row.status, row.attempts) for row in rows]


def test_claim_merges_an_items_events(db: Conn) -> None:
    events.record(db, [PAGE, ISSUE, PAGE])
    with db.transaction():
        claimed = events.claim(db)
        assert claimed is not None
        assert (claimed.item.source, claimed.item.item_id, len(claimed.event_ids)) == ("bookstack", "58", 2)
        events.finish(db, claimed)
    assert statuses(db) == [("58", "done", 0), ("653", "pending", 0), ("58", "done", 0)]


def test_temporary_errors_retry_then_fail_and_replay(db: Conn) -> None:
    settings = get_settings().sync.model_copy(update={"max_attempts": 2})
    events.record(db, [PAGE])
    with db.transaction():
        claimed = events.claim(db)
        assert claimed is not None
        assert events.retry_or_fail(db, claimed, "timeout", True, settings) == "pending"
    with db.transaction():
        assert events.claim(db) is None  # waits for its backoff
    db.execute("update sync.events set next_attempt_at = now()")
    with db.transaction():
        claimed = events.claim(db)
        assert claimed is not None and claimed.attempts == 1
        assert events.retry_or_fail(db, claimed, "timeout", True, settings) == "failed"
    assert statuses(db) == [("58", "failed", 2)]
    assert events.replay(db) == 1
    assert statuses(db) == [("58", "pending", 0)]


def test_a_permanent_error_fails_at_once(db: Conn) -> None:
    events.record(db, [ISSUE])
    with db.transaction():
        claimed = events.claim(db)
        assert claimed is not None
        assert events.retry_or_fail(db, claimed, "401", False, get_settings().sync) == "failed"


def test_backoff_doubles_with_jitter() -> None:
    settings = get_settings().sync
    for attempts in range(1, settings.max_attempts):
        wait = events.backoff_seconds(attempts, settings)
        expected = settings.retry_base_seconds * 2 ** (attempts - 1)
        assert expected * (1 - settings.retry_jitter) <= wait <= expected * (1 + settings.retry_jitter)
