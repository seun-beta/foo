"""A real full crawl of the seeded systems into a throwaway database, once per test
session (about two minutes). Needs the stack and foo-db running."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest

from foo_coworkers.contracts import CallContext, Scope
from foo_coworkers.db import migrate
from foo_coworkers.knowledge import Knowledge, build
from foo_coworkers.knowledge.crawl import crawl
from foo_coworkers.settings import Settings, get_settings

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


@contextmanager
def scratch_database() -> Iterator[Settings]:
    """Settings pointing at a new, migrated, empty database, dropped afterwards."""
    base = get_settings()
    name = f"test_knowledge_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(base.db_url, autocommit=True) as admin:
        admin.execute(f"create database {name}")
    url = base.db_url.rsplit("/", 1)[0] + "/" + name
    try:
        with psycopg.connect(url) as conn:
            migrate(conn)
        yield base.model_copy(update={"db_url": url})
    finally:
        with psycopg.connect(base.db_url, autocommit=True) as admin:
            admin.execute(f"drop database {name} with (force)")


@pytest.fixture(scope="session")
def scratch_settings() -> Iterator[Settings]:
    with scratch_database() as settings:
        yield settings


@pytest.fixture(scope="session")
def crawl_report(scratch_settings: Settings, knowledge: Knowledge) -> dict[str, Any]:
    index = knowledge.index
    return crawl(knowledge.conn, index.connectors, index.embedder, scratch_settings, full=True)


@pytest.fixture(scope="session")
def knowledge(scratch_settings: Settings) -> Iterator[Knowledge]:
    knowledge = build(scratch_settings)
    yield knowledge
    knowledge.close()


@pytest.fixture(scope="session")
def crawled(knowledge: Knowledge, crawl_report: dict[str, Any]) -> Knowledge:
    """The knowledge layer after a full crawl."""
    return knowledge
