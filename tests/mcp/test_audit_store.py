"""The Postgres audit store, against a throwaway database on foo-db."""

from collections.abc import Iterator

import psycopg
import pytest

from foo_coworkers.contracts import AuditEntry, CallContext
from foo_coworkers.db import MIGRATIONS, migrate
from foo_coworkers.mcp.audit import AuditStore
from tests.test_db import scratch_db  # noqa: F401  (fixture)

CTX = CallContext("u1", "lee.kowalski", "c1", "O", "t1", "b1")


@pytest.fixture
def store(scratch_db: psycopg.Connection[tuple[object, ...]]) -> Iterator[AuditStore]:  # noqa: F811
    migrate(scratch_db, MIGRATIONS)
    url = scratch_db.info.dsn
    yield AuditStore(lambda: psycopg.connect(url, password="foopass"))


def test_record_writes_one_row(store: AuditStore, scratch_db: psycopg.Connection[tuple[object, ...]]) -> None:  # noqa: F811
    store.record(AuditEntry("search_knowledge", CTX, {"query": "vpn"}, "ok", "shown=1", ("d1",)))
    row = scratch_db.execute(
        "select tool, username, channel_type, bot_user_id, arguments, outcome, detail, result_doc_ids"
        " from audit.tool_calls"
    ).fetchall()
    assert row == [("search_knowledge", "lee.kowalski", "O", "b1", {"query": "vpn"}, "ok", "shown=1", ["d1"])]


def test_write_keys(store: AuditStore) -> None:
    assert store.claim_write("k", "create_ticket", "u1") == ("new", None)
    assert store.claim_write("k", "create_ticket", "u1") == ("running", None)
    store.finish_write("k", "Ticket #5")
    assert store.claim_write("k", "create_ticket", "u1") == ("done", "Ticket #5")
    store.release_write("k")  # a finished write is never released
    assert store.claim_write("k", "create_ticket", "u1") == ("done", "Ticket #5")


def test_released_claim_can_run_again(store: AuditStore) -> None:
    store.claim_write("k", "create_ticket", "u1")
    store.release_write("k")
    assert store.claim_write("k", "create_ticket", "u1") == ("new", None)
