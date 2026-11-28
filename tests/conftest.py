"""Fixtures shared by every test package."""

import uuid
from collections.abc import Iterator

import psycopg
import pytest

from foo_coworkers.settings import get_settings


@pytest.fixture
def scratch_db() -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    """A throwaway database on foo-db, dropped afterwards."""
    name = f"test_{uuid.uuid4().hex[:8]}"
    admin_url = get_settings().db_url
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f"create database {name}")
    try:
        with psycopg.connect(admin_url.rsplit("/", 1)[0] + "/" + name) as conn:
            yield conn
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f"drop database {name} with (force)")
