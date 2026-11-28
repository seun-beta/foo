from pathlib import Path

import psycopg
import pytest

from foo_coworkers.db import fetch_values, migrate, pending


def test_migrate_runs_once_in_order(
    scratch_db: psycopg.Connection[tuple[object, ...]], tmp_path: Path
) -> None:
    (tmp_path / "002_b.sql").write_text("insert into t values (2);")
    (tmp_path / "001_a.sql").write_text("create table t (n int); insert into t values (1);")
    assert migrate(scratch_db, tmp_path) == ["001_a.sql", "002_b.sql"]
    assert migrate(scratch_db, tmp_path) == []
    assert fetch_values(scratch_db, "select n from t order by n") == [1, 2]


def test_failed_migration_is_not_recorded(
    scratch_db: psycopg.Connection[tuple[object, ...]], tmp_path: Path
) -> None:
    (tmp_path / "001_bad.sql").write_text("create table x (n int); select broken;")
    with pytest.raises(psycopg.Error):
        migrate(scratch_db, tmp_path)
    scratch_db.rollback()
    assert [path.name for path in pending(scratch_db, tmp_path)] == ["001_bad.sql"]
