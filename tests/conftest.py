import os
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from foo_coworkers import db
from foo_coworkers.models import Base
from foo_coworkers.settings import get_settings

# No traces from tests: set before anything reads the (cached) settings.
os.environ["FOO_TRACING__ENABLED"] = "false"

TABLES = ", ".join(table.fullname for table in Base.metadata.sorted_tables)


@contextmanager
def scratch_database() -> Iterator[str]:
    base = get_settings().db_url
    admin_url = base.replace("postgresql+psycopg://", "postgresql://", 1)
    name = f"test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f"create database {name}")
    try:
        yield base.rsplit("/", 1)[0] + "/" + name
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f"drop database {name} with (force)")


@pytest.fixture(scope="session")
async def scratch_engine() -> AsyncIterator[AsyncEngine]:
    with scratch_database() as url:
        engine = db.engine(url)
        await db.create_schema(engine)
        yield engine
        await engine.dispose()


@pytest.fixture
async def sessions(scratch_engine: AsyncEngine) -> db.Sessions:
    async with scratch_engine.begin() as conn:
        await conn.execute(text(f"truncate {TABLES} restart identity cascade"))
    return db.sessions(scratch_engine)
