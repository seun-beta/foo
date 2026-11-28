"""A real full crawl of the seeded systems into a throwaway database, once per test
session (about two minutes). Needs the stack and foo-db running."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers import db
from foo_coworkers.contracts import CallContext, Scope
from foo_coworkers.knowledge import Knowledge, KnowledgeServices
from foo_coworkers.knowledge.crawl import crawl
from foo_coworkers.settings import Settings, get_settings
from tests.conftest import scratch_database

ALL = Scope(sources=frozenset({"bookstack", "redmine", "gitea", "mattermost"}))


def dm(username: str) -> CallContext:
    """A DM context for ``username`` (ids are not used by the knowledge layer)."""
    return CallContext(
        user_id=f"id-{username}",
        username=username,
        channel_id="dm",
        channel_type="D",
        team_id="",
        bot_user_id="bot",
    )


async def query(session: AsyncSession, sql: str, **params: Any) -> list[Row[Any]]:
    """Rows of a plain SQL query, for checks the index's own methods don't cover."""
    return list((await session.execute(text(sql), params)).all())


@pytest.fixture(scope="session")
def scratch_settings() -> Iterator[Settings]:
    with scratch_database() as url:
        yield get_settings().model_copy(update={"db_url": url})


@pytest.fixture(scope="session")
async def index_sessions(scratch_settings: Settings) -> AsyncIterator[db.Sessions]:
    engine = db.engine(scratch_settings.db_url)
    await db.create_schema(engine)
    yield db.sessions(engine)
    await engine.dispose()


@pytest.fixture(scope="session")
async def services(scratch_settings: Settings) -> AsyncIterator[KnowledgeServices]:
    services = await KnowledgeServices.open(scratch_settings)
    yield services
    await services.aclose()


@pytest.fixture(scope="session")
async def knowledge(services: KnowledgeServices, index_sessions: db.Sessions) -> AsyncIterator[Knowledge]:
    """The knowledge layer over one session for the whole test run (committed per test)."""
    async with index_sessions() as session:
        yield services.knowledge(session)


@pytest.fixture(scope="session")
async def crawl_report(
    services: KnowledgeServices, index_sessions: db.Sessions, scratch_settings: Settings
) -> dict[str, Any]:
    return await crawl(index_sessions, services.connectors, services.embedder, scratch_settings, full=True)


@pytest.fixture
async def crawled(knowledge: Knowledge, crawl_report: dict[str, Any]) -> AsyncIterator[Knowledge]:
    """The knowledge layer after a full crawl; what a test changes is committed after it."""
    yield knowledge
    await knowledge.index.session.commit()
