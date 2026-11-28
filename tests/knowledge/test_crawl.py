"""The full crawl of the seeded data, the incremental crawl and the denylist (D-05)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from foo_coworkers.knowledge import Knowledge, connect, ownership, signals
from foo_coworkers.knowledge.crawl import crawl, crawl_source
from foo_coworkers.knowledge.store import purge_denied
from foo_coworkers.settings import Settings
from tests.knowledge.conftest import ALL, dm, scratch_database


def test_full_crawl_covers_every_source(crawl_report: dict[str, Any]) -> None:
    for source in ("bookstack", "redmine", "gitea", "mattermost"):
        assert crawl_report[source]["documents"] > 0, source
        assert crawl_report[source]["memberships"] > 0, source
    assert crawl_report["signals"]["disputes"] > 0
    assert crawl_report["ownership_evidence"] > 0


def test_incremental_after_full(crawled: Knowledge, scratch_settings: Settings) -> None:
    index = crawled.index
    report = crawl(crawled.conn, index.connectors, index.embedder, scratch_settings, full=False)
    assert all(report[s]["embedded"] == 0 for s in ("bookstack", "redmine", "gitea"))


def test_incremental_refuses_without_a_full_crawl(knowledge: Knowledge) -> None:
    with scratch_database() as empty, connect(empty) as conn:
        connector = knowledge.index.connectors["bookstack"]
        with pytest.raises(RuntimeError, match="run a full crawl first"):
            crawl_source(conn, connector, knowledge.index.embedder, empty.denylist, full=False)


def test_restricted_content_is_never_indexed(crawled: Knowledge, scratch_settings: Settings) -> None:
    rows = crawled.conn.execute("select source, container, body from knowledge.documents").fetchall()
    assert not [r for r in rows if scratch_settings.denylist.blocks(r[0], r[1])]
    containers = {(r[0], r[1]) for r in rows}
    for channel in ("payroll", "hr-cases", "security-private", "exec-private", "team-exec-staff"):
        assert ("mattermost", channel) not in containers
    assert ("bookstack", "people-ops-confidential") not in containers
    assert ("redmine", "security") not in containers and ("redmine", "people") not in containers
    # The confidential page's text appears nowhere.
    assert not [r for r in rows if "Case details live in the case system only" in r[2]]
    # Still indexed: a private channel that isn't restricted, and People Ops' open book.
    assert ("mattermost", "team-legal-ip") in containers and ("bookstack", "people-ops") in containers


def test_restricted_principals_are_never_recorded(crawled: Knowledge) -> None:
    principals = {r[0] for r in crawled.conn.execute("select distinct principal from knowledge.memberships")}
    assert "redmine:project:security" not in principals
    assert "redmine:project:people" not in principals
    groups = {r[0] for r in crawled.conn.execute("select name from knowledge.groups")}
    assert not groups & {"payroll", "hr-cases", "security-private", "exec-private", "team-exec-staff"}


def test_people_ops_member_cannot_find_the_confidential_book(crawled: Knowledge) -> None:
    member = crawled.conn.execute(
        "select username from knowledge.memberships where principal = 'bookstack:role:5' limit 1"
    ).fetchone()
    assert member is not None
    hits = crawled.index.search("employee relations case procedure", ctx=dm(member[0]), scope=ALL, k=8)
    assert all(h.container != "people-ops-confidential" for h in hits)


def test_purge_removes_newly_denied_content(crawled: Knowledge, scratch_settings: Settings) -> None:
    denylist = scratch_settings.denylist
    stricter = replace(denylist, books=denylist.books | {"legal"})
    before = crawled.conn.execute(
        "select count(*) from knowledge.documents where source = 'bookstack' and container = 'legal'"
    ).fetchone()
    assert before is not None and before[0] > 0
    assert purge_denied(crawled.conn, stricter) == before[0]
    index = crawled.index
    crawl_source(crawled.conn, index.connectors["bookstack"], index.embedder, denylist, full=True)
    # links to the purged pages went with them
    signals.refresh(crawled.conn, datetime.now(UTC), scratch_settings.knowledge)
    ownership.rebuild(crawled.conn, datetime.now(UTC), scratch_settings.ownership)
    after = crawled.conn.execute(
        "select count(*) from knowledge.documents where source = 'bookstack' and container = 'legal'"
    ).fetchone()
    assert after == before
