"""Connection to our database (foo-db, D-29) and a minimal SQL migrations runner.

Migrations are plain SQL files in ``migrations/`` named ``NNN_description.sql``.
They run in name order, each in its own transaction, and are recorded in
``public.schema_migrations``. A file is never re-run once recorded.

    python -m foo_coworkers.db migrate
"""

from __future__ import annotations

import sys
from pathlib import Path

import psycopg

from foo_coworkers.settings import ROOT, get_settings

MIGRATIONS = ROOT / "migrations"


def connect() -> psycopg.Connection[tuple[object, ...]]:
    return psycopg.connect(get_settings().db_url)


def pending(conn: psycopg.Connection[tuple[object, ...]], directory: Path = MIGRATIONS) -> list[Path]:
    conn.execute(
        "create table if not exists public.schema_migrations ("
        " name text primary key, applied_at timestamptz not null default now())"
    )
    applied = {row[0] for row in conn.execute("select name from public.schema_migrations")}
    conn.commit()
    return [p for p in sorted(directory.glob("*.sql")) if p.name not in applied]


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
