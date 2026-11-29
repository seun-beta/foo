"""Fixtures shared by every test package."""

import os
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

import psycopg
import pytest

from foo_coworkers import db
from foo_coworkers.settings import get_settings

# No traces from tests: set before anything reads the (cached) settings.
os.environ["FOO_TRACING__ENABLED"] = "false"


def plain_url(url: str) -> str:
    """The SQLAlchemy URL without its driver, for psycopg itself."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


@contextmanager
def scratch_database() -> Iterator[str]:
    """A throwaway database on foo-db (its SQLAlchemy URL), dropped afterwards."""
    base = get_settings().db_url
    name = f"test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(plain_url(base), autocommit=True) as admin:
        admin.execute(f"create database {name}")
    try:
        yield base.rsplit("/", 1)[0] + "/" + name
    finally:
        with psycopg.connect(plain_url(base), autocommit=True) as admin:
            admin.execute(f"drop database {name} with (force)")


@pytest.fixture
async def sessions() -> AsyncIterator[db.Sessions]:
    """Sessions on a throwaway database with every table created."""
    with scratch_database() as url:
        engine = db.engine(url)
        await db.create_schema(engine)
        yield db.sessions(engine)
        await engine.dispose()
