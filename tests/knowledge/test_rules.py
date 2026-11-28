"""The pure rules: chunking, staleness, disputes, ownership parsing and the denylist."""

from __future__ import annotations

from datetime import UTC, datetime

from foo_coworkers.knowledge.denylist import is_denied
from foo_coworkers.knowledge.embed import CHUNK_CHARS, chunk
from foo_coworkers.knowledge.ownership import DocRow, build_evidence, catalog_rows, codeowners, mentions
from foo_coworkers.knowledge.signals import dispute_line, staleness, urls
from foo_coworkers.settings import get_settings

NOW = datetime(2026, 11, 28, tzinfo=UTC)
RECENT = datetime(2026, 9, 1, tzinfo=UTC)


def test_chunks_carry_the_title_and_respect_the_size() -> None:
    body = "\n".join(f"line {i} " + "x" * 90 for i in range(40))
    pieces = chunk("Runbook: identity", body)
    assert len(pieces) > 1
    assert all(p.startswith("Runbook: identity\n") for p in pieces)
    assert all(len(p) <= CHUNK_CHARS + len("Runbook: identity\n") for p in pieces)
    assert chunk("Empty", "") == ["Empty"]


def test_review_markers_decide_staleness() -> None:
    assert staleness("*Last reviewed: 2024. Owner: x.*", RECENT, NOW, ages=True) == "last reviewed 2024"
    assert staleness("*Last reviewed: this month.*", datetime(2020, 1, 1, tzinfo=UTC), NOW, ages=True) is None
    assert staleness("*Last full review: over a year ago.*", RECENT, NOW, ages=True) is not None
    assert staleness("Approved by Legal, last reviewed two years ago.", RECENT, NOW, ages=True) is not None
    assert staleness("Last reviewed: 2026.", RECENT, NOW, ages=True) is None


def test_only_wiki_pages_age_out() -> None:
    old = datetime(2024, 9, 5, tzinfo=UTC)
    assert staleness("no marker", old, NOW, ages=True) == "not updated since 2024-09-05"
    assert staleness("no marker", old, NOW, ages=False) is None


def test_chat_disputes() -> None:
    assert dispute_line("a: Following the runbook...\nb: dc1 is gone") == "b: dc1 is gone"
    assert dispute_line("a: Is the approved answer still right? http://x") is not None
    assert dispute_line("a: New travel policy is live: http://x") is None
    assert urls("see [#12](http://localhost:3080/issues/12). and http://h/p.") == {
        "http://localhost:3080/issues/12",
        "http://h/p",
    }


def test_codeowners_and_catalog_parsing() -> None:
    owners, dissolved = codeowners("* @foo/team-eng-billing\n# was: @foo/team-atlas (team dissolved)\n")
    assert owners == ["team-eng-billing"]
    assert dissolved == {"team-atlas"}
    table = "intro\n\n| Service | Owner | Runbook |\n|---|---|---|\n| billing | team-atlas | - |\n"
    assert catalog_rows(table) == [("billing", "team-atlas")]
    assert mentions("billing", "Who owns billing these days?")
    assert not mentions("billing", "team-eng-billing")


def _doc(doc_id: str, source: str, container: str, title: str, body: str, owner: str | None = None) -> DocRow:
    return DocRow(
        doc_id, source, container, f"http://x/{doc_id}", title, body, RECENT, owner, ["public"], None
    )


def test_catalog_entries_contradicted_by_codeowners_are_stale() -> None:
    docs = [
        _doc("gitea:file:foo/billing:CODEOWNERS", "gitea", "foo/billing", "foo/billing: CODEOWNERS",
             "* @foo/team-eng-billing\n# was: @foo/team-atlas (team dissolved)\n"),
        _doc("gitea:file:foo/checkout:CODEOWNERS", "gitea", "foo/checkout", "foo/checkout: CODEOWNERS",
             "* @foo/team-eng-checkout\n"),
        _doc("bookstack:page:10", "bookstack", "engineering-handbook", "Service Catalog",
             "| Service | Owner |\n|---|---|\n| billing | team-atlas |\n| checkout | team-eng-checkout |\n"),
        _doc("redmine:issue:1", "redmine", "eng", "#1 Flaky test in billing", "", owner="lee.kowalski"),
        _doc("mattermost:thread:t", "mattermost", "eng-all", "~eng-all: who",
             "a: Who owns billing? The catalog says team-atlas but I don't think that team exists anymore"),
    ]  # fmt: skip
    rows = build_evidence(docs, {"team-eng-billing", "team-eng-checkout"}, NOW)
    by = {(r.entity, r.who, r.kind): r for r in rows}
    assert not by[("billing", "team-eng-billing", "codeowners")].stale
    atlas = by[("billing", "team-atlas", "catalog")]
    assert atlas.stale and "dissolved" in atlas.detail and "contradicted" in atlas.detail
    assert not by[("checkout", "team-eng-checkout", "catalog")].stale
    assert by[("billing", "lee.kowalski", "assignee")].weight < 0.2
    assert by[("billing", "team-atlas", "chat")].disputes


def test_denylist_defaults() -> None:
    settings = get_settings()
    for channel in ("payroll", "hr-cases", "security-private", "exec-private", "team-exec-staff"):
        assert is_denied(settings, "mattermost", channel)
    assert not is_denied(settings, "mattermost", "team-eng-security-appsec")
    assert not is_denied(settings, "mattermost", "team-legal-ip")
    assert is_denied(settings, "bookstack", "people-ops-confidential")
    assert not is_denied(settings, "bookstack", "people-ops")
    assert is_denied(settings, "redmine", "security") and is_denied(settings, "redmine", "people")
    assert not is_denied(settings, "redmine", "eng")
