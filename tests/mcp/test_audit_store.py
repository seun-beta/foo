"""The Postgres audit store, against a throwaway database on foo-db."""

from sqlalchemy import select

from foo_coworkers.contracts import AuditEntry, CallContext
from foo_coworkers.db import Sessions
from foo_coworkers.mcp.audit import AuditStore
from foo_coworkers.models import ToolCall

CTX = CallContext("u1", "lee.kowalski", "c1", "O", "t1", "b1")


async def test_record_writes_one_row(sessions: Sessions) -> None:
    await AuditStore(sessions).record(
        AuditEntry("search_knowledge", CTX, {"query": "vpn"}, "ok", "shown=1", ("d1",))
    )
    async with sessions() as session:
        rows = list(await session.scalars(select(ToolCall)))
    assert [
        (row.tool, row.username, row.channel_type, row.bot_user_id, row.arguments, row.outcome, row.detail)
        for row in rows
    ] == [("search_knowledge", "lee.kowalski", "O", "b1", {"query": "vpn"}, "ok", "shown=1")]
    assert rows[0].result_doc_ids == ["d1"]


async def test_write_keys(sessions: Sessions) -> None:
    store = AuditStore(sessions)
    assert await store.claim_write("k", "create_ticket", "u1") == ("new", None)
    assert await store.claim_write("k", "create_ticket", "u1") == ("running", None)
    await store.finish_write("k", "Ticket #5")
    assert await store.claim_write("k", "create_ticket", "u1") == ("done", "Ticket #5")
    await store.release_write("k")  # a finished write is never released
    assert await store.claim_write("k", "create_ticket", "u1") == ("done", "Ticket #5")


async def test_released_claim_can_run_again(sessions: Sessions) -> None:
    store = AuditStore(sessions)
    await store.claim_write("k", "create_ticket", "u1")
    await store.release_write("k")
    assert await store.claim_write("k", "create_ticket", "u1") == ("new", None)
