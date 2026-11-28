"""Shared setup for the security tests: a migrated throwaway database and a connect() for it."""

from __future__ import annotations

from collections.abc import Callable

import psycopg
import pytest

from foo_coworkers.db import migrate
from foo_coworkers.settings import SecuritySettings, get_settings

Conn = psycopg.Connection[tuple[object, ...]]


@pytest.fixture
def db_connect(scratch_db: Conn) -> Callable[[], Conn]:
    """A connect() for a throwaway foo-db database with all migrations applied."""
    migrate(scratch_db)
    scratch_db.commit()
    url = scratch_db.info.dsn

    def connect() -> Conn:
        return psycopg.connect(url, password=scratch_db.info.password)

    return connect


def security_settings(**changes: object) -> SecuritySettings:
    return get_settings().security.model_copy(update=changes)
