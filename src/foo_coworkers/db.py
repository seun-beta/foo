"""foo-db (D-29) through async SQLAlchemy (D-64): the engine, sessions and the schema.

python -m foo_coworkers.db create    # extension, schemas and tables (idempotent)
python -m foo_coworkers.db reset     # drop our schemas, then create (full dev mode)
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from foo_coworkers.models import SCHEMAS, Base
from foo_coworkers.settings import get_settings

Sessions = async_sessionmaker[AsyncSession]


def engine(url: str) -> AsyncEngine:
    return create_async_engine(url)


def sessions(db_engine: AsyncEngine) -> Sessions:
    return async_sessionmaker(db_engine, expire_on_commit=False)


@asynccontextmanager
async def session_scope(factory: Sessions) -> AsyncIterator[AsyncSession]:
    """One session, committed if the work succeeds and rolled back if it raises."""
    async with factory() as session, session.begin():
        yield session


async def create_schema(db_engine: AsyncEngine) -> None:
    async with db_engine.begin() as conn:
        await conn.execute(text("create extension if not exists vector"))
        for schema in SCHEMAS:
            await conn.execute(text(f"create schema if not exists {schema}"))
        await conn.run_sync(Base.metadata.create_all)


async def drop_schema(db_engine: AsyncEngine) -> None:
    async with db_engine.begin() as conn:
        for schema in SCHEMAS:
            await conn.execute(text(f"drop schema if exists {schema} cascade"))


COMMANDS = {
    "create": [create_schema],
    "reset": [drop_schema, create_schema],
}


async def run(command: str) -> None:
    db_engine = engine(get_settings().db_url)
    for step in COMMANDS[command]:
        await step(db_engine)
    await db_engine.dispose()
    print(f"{command}: done")


def main() -> None:
    if sys.argv[1:] not in [[command] for command in COMMANDS]:
        sys.exit("usage: python -m foo_coworkers.db create | reset")
    asyncio.run(run(sys.argv[1]))


if __name__ == "__main__":
    main()
