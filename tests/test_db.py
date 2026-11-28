import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from foo_coworkers.db import migrate, pending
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


def test_migrate_runs_once_in_order(
    scratch_db: psycopg.Connection[tuple[object, ...]], tmp_path: Path
) -> None:
    (tmp_path / "002_b.sql").write_text("insert into t values (2);")
    (tmp_path / "001_a.sql").write_text("create table t (n int); insert into t values (1);")
    assert migrate(scratch_db, tmp_path) == ["001_a.sql", "002_b.sql"]
    assert migrate(scratch_db, tmp_path) == []
    assert [r[0] for r in scratch_db.execute("select n from t order by n")] == [1, 2]


def test_failed_migration_is_not_recorded(
    scratch_db: psycopg.Connection[tuple[object, ...]], tmp_path: Path
) -> None:
    (tmp_path / "001_bad.sql").write_text("create table x (n int); select broken;")
    with pytest.raises(psycopg.Error):
        migrate(scratch_db, tmp_path)
    scratch_db.rollback()
    assert [p.name for p in pending(scratch_db, tmp_path)] == ["001_bad.sql"]
