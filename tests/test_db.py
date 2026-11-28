from sqlalchemy import func, select, text

from foo_coworkers import db
from foo_coworkers.models import SCHEMAS, Document
from tests.conftest import scratch_database


async def test_create_makes_every_schema_and_is_idempotent() -> None:
    with scratch_database() as url:
        engine = db.engine(url)
        await db.create_schema(engine)
        await db.create_schema(engine)
        async with engine.connect() as conn:
            found = await conn.scalars(
                text("select schema_name from information_schema.schemata where schema_name = any(:names)"),
                {"names": list(SCHEMAS)},
            )
            assert sorted(found) == sorted(SCHEMAS)
        await engine.dispose()


async def test_reset_empties_the_tables(sessions: db.Sessions) -> None:
    engine = sessions.kw["bind"]
    async with db.session_scope(sessions) as session:
        session.add(
            Document(
                doc_id="d",
                source="bookstack",
                container="c",
                url="u",
                title="t",
                body="b",
                updated_at=func.now(),
                owner=None,
                visibility=["public"],
            )
        )
    await db.drop_schema(engine)
    await db.create_schema(engine)
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Document)) == 0
