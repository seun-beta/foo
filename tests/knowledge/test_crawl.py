"""The full crawl of the seeded data, the incremental crawl and the denylist (D-05)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import pytest

from foo_coworkers.contracts import Source
from foo_coworkers.db import fetch_rows, fetch_value, fetch_values
from foo_coworkers.knowledge import Knowledge, connect, ownership, signals
from foo_coworkers.knowledge.crawl import crawl, crawl_source
from foo_coworkers.knowledge.store import purge_denied
from foo_coworkers.settings import Settings
from tests.knowledge.conftest import ALL, dm, scratch_database


@dataclass(frozen=True)
class Indexed:
    source: Source
    container: str
    body: str


LEGAL_PAGES = "select count(*) from knowledge.documents where source = 'bookstack' and container = 'legal'"


def test_full_crawl_covers_every_source(crawl_report: dict[str, Any]) -> None:
    for source in ("bookstack", "redmine", "gitea", "mattermost"):
        assert crawl_report[source]["documents"] > 0, source
        assert crawl_report[source]["memberships"] > 0, source
    assert crawl_report["signals"]["disputes"] > 0
    assert crawl_report["ownership_evidence"] > 0


def test_incremental_after_full(crawled: Knowledge, scratch_settings: Settings) -> None:
    index = crawled.index
    report = crawl(crawled.conn, index.connectors, index.embedder, scratch_settings, full=False)
    assert all(report[source]["embedded"] == 0 for source in ("bookstack", "redmine", "gitea"))


def test_incremental_refuses_without_a_full_crawl(knowledge: Knowledge) -> None:
    with scratch_database() as empty, connect(empty) as conn:
        connector = knowledge.index.connectors["bookstack"]
        with pytest.raises(RuntimeError, match="run a full crawl first"):
            crawl_source(conn, connector, knowledge.index.embedder, empty.denylist, full=False)


def test_restricted_content_is_never_indexed(crawled: Knowledge, scratch_settings: Settings) -> None:
    docs = fetch_rows(crawled.conn, Indexed, "select source, container, body from knowledge.documents")
    assert not [doc for doc in docs if scratch_settings.denylist.blocks(doc.source, doc.container)]
    containers = {(doc.source, doc.container) for doc in docs}
    for channel in ("payroll", "hr-cases", "security-private", "exec-private", "team-exec-staff"):
        assert ("mattermost", channel) not in containers
    assert ("bookstack", "people-ops-confidential") not in containers
    assert ("redmine", "security") not in containers and ("redmine", "people") not in containers
    # The confidential page's text appears nowhere.
    assert not [doc for doc in docs if "Case details live in the case system only" in doc.body]
    # Still indexed: a private channel that isn't restricted, and People Ops' open book.
    assert ("mattermost", "team-legal-ip") in containers and ("bookstack", "people-ops") in containers


def test_restricted_principals_are_never_recorded(crawled: Knowledge) -> None:
    principals = set(fetch_values(crawled.conn, "select distinct principal from knowledge.memberships"))
    assert "redmine:project:security" not in principals
    assert "redmine:project:people" not in principals
    groups = set(fetch_values(crawled.conn, "select name from knowledge.groups"))
    assert not groups & {"payroll", "hr-cases", "security-private", "exec-private", "team-exec-staff"}


def test_people_ops_member_cannot_find_the_confidential_book(crawled: Knowledge) -> None:
    member = fetch_value(
        crawled.conn,
        "select username from knowledge.memberships where principal = 'bookstack:role:5' limit 1",
    )
    assert member is not None
    hits = crawled.index.search("employee relations case procedure", ctx=dm(member), scope=ALL, limit=8)
    assert all(hit.container != "people-ops-confidential" for hit in hits)


def test_purge_removes_newly_denied_content(crawled: Knowledge, scratch_settings: Settings) -> None:
    denylist = scratch_settings.denylist
    stricter = replace(denylist, books=denylist.books | {"legal"})
    before = fetch_value(crawled.conn, LEGAL_PAGES)
    assert before > 0
    assert purge_denied(crawled.conn, stricter) == before
    index = crawled.index
    crawl_source(crawled.conn, index.connectors["bookstack"], index.embedder, denylist, full=True)
    # links to the purged pages went with them
    signals.refresh(crawled.conn, datetime.now(UTC), scratch_settings.knowledge)
    ownership.rebuild(crawled.conn, datetime.now(UTC), scratch_settings.ownership)
    assert fetch_value(crawled.conn, LEGAL_PAGES) == before
