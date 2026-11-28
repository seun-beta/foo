"""Connection to our database (foo-db, D-29), named-row queries, and a minimal SQL
migrations runner.

Migrations are plain SQL files in ``migrations/`` named ``NNN_description.sql``.
They run in name order, each in its own transaction, and are recorded in
``public.schema_migrations``. A file is never re-run once recorded.

    python -m foo_coworkers.db migrate
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import psycopg
from psycopg.abc import Params
from psycopg.rows import class_row, scalar_row

from foo_coworkers.settings import ROOT, get_settings

MIGRATIONS = ROOT / "migrations"


def connect() -> psycopg.Connection[tuple[object, ...]]:
    return psycopg.connect(get_settings().db_url)


def fetch_rows[Row](
    conn: psycopg.Connection[Any], row_type: type[Row], query: str, params: Params | None = None
) -> list[Row]:
    """Every row of ``query`` as a ``row_type``: a dataclass whose fields are the columns."""
    with conn.cursor(row_factory=class_row(row_type)) as cursor:
        return cursor.execute(query, params).fetchall()


def fetch_values(conn: psycopg.Connection[Any], query: str, params: Params | None = None) -> list[Any]:
    """The first column of every row of ``query``."""
    with conn.cursor(row_factory=scalar_row) as cursor:
        return cursor.execute(query, params).fetchall()


def fetch_value(conn: psycopg.Connection[Any], query: str, params: Params | None = None) -> Any:
    """The first column of the first row of ``query``; None when there is no row."""
    with conn.cursor(row_factory=scalar_row) as cursor:
        return cursor.execute(query, params).fetchone()


def pending(conn: psycopg.Connection[tuple[object, ...]], directory: Path = MIGRATIONS) -> list[Path]:
    conn.execute(
        "create table if not exists public.schema_migrations ("
        " name text primary key, applied_at timestamptz not null default now())"
    )
    applied = set(fetch_values(conn, "select name from public.schema_migrations"))
    conn.commit()
    return [path for path in sorted(directory.glob("*.sql")) if path.name not in applied]


def migrate(conn: psycopg.Connection[tuple[object, ...]], directory: Path = MIGRATIONS) -> list[str]:
    done = []
    for path in pending(conn, directory):
        with conn.transaction():
            conn.execute(path.read_text())  # trusted local SQL file
            conn.execute("insert into public.schema_migrations (name) values (%s)", (path.name,))
        done.append(path.name)
    return done


def main() -> None:
    if sys.argv[1:] != ["migrate"]:
        sys.exit("usage: python -m foo_coworkers.db migrate")
    with connect() as conn:
        for name in migrate(conn):
            print("applied", name)


if __name__ == "__main__":
    main()
