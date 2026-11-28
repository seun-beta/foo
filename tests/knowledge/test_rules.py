"""The pure rules: chunking, staleness, disputes and ownership parsing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from foo_coworkers.contracts import PUBLIC, SearchHit, Source
from foo_coworkers.knowledge.claims import claims, disagreements
from foo_coworkers.knowledge.embed import chunk
from foo_coworkers.knowledge.index import near_duplicate, title_words
from foo_coworkers.knowledge.ownership import DocRow, build_evidence, catalog_rows, codeowners, mentions
from foo_coworkers.knowledge.signals import dispute_line, staleness, urls
from foo_coworkers.settings import get_settings

KNOWLEDGE = get_settings().knowledge
OWNERSHIP = get_settings().ownership
MAX_AGE = timedelta(days=KNOWLEDGE.stale_after_days)
NOW = datetime(2026, 11, 28, tzinfo=UTC)
RECENT = datetime(2026, 9, 1, tzinfo=UTC)


def test_chunks_carry_the_title_and_respect_the_size() -> None:
    body = "\n".join(f"line {number} " + "x" * 90 for number in range(40))
    pieces = chunk("Runbook: identity", body, KNOWLEDGE.chunk_chars)
    assert len(pieces) > 1
    assert all(piece.startswith("Runbook: identity\n") for piece in pieces)
    assert all(len(piece) <= KNOWLEDGE.chunk_chars + len("Runbook: identity\n") for piece in pieces)
    assert chunk("Empty", "", KNOWLEDGE.chunk_chars) == ["Empty"]


def test_review_markers_decide_staleness() -> None:
    assert (
        staleness("*Last reviewed: 2024. Owner: x.*", RECENT, NOW, ages=True, max_age=MAX_AGE)
        == "last reviewed 2024"
    )
    assert (
        staleness(
            "*Last reviewed: this month.*", datetime(2020, 1, 1, tzinfo=UTC), NOW, ages=True, max_age=MAX_AGE
        )
        is None
    )
    assert (
        staleness("*Last full review: over a year ago.*", RECENT, NOW, ages=True, max_age=MAX_AGE) is not None
    )
    assert (
        staleness("Approved by Legal, last reviewed two years ago.", RECENT, NOW, ages=True, max_age=MAX_AGE)
        is not None
    )
    assert staleness("Last reviewed: 2026.", RECENT, NOW, ages=True, max_age=MAX_AGE) is None


def test_only_wiki_pages_age_out() -> None:
    old = datetime(2024, 9, 5, tzinfo=UTC)
    assert staleness("no marker", old, NOW, ages=True, max_age=MAX_AGE) == "not updated since 2024-09-05"
    assert staleness("no marker", old, NOW, ages=False, max_age=MAX_AGE) is None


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
        _doc("gitea:file:foo/billing:README.md", "gitea", "foo/billing", "foo/billing: README.md",
             "# billing\n\nOwned by **team-atlas**. On-call: ~incidents.\n"),
        _doc("bookstack:page:10", "bookstack", "engineering-handbook", "Service Catalog",
             "| Service | Owner |\n|---|---|\n| billing | team-atlas |\n| checkout | team-eng-checkout |\n"),
        _doc("redmine:issue:1", "redmine", "eng", "#1 Flaky test in billing", "", owner="lee.kowalski"),
        _doc("mattermost:thread:t", "mattermost", "eng-all", "~eng-all: who",
             "a: Who owns billing? The catalog says team-atlas but I don't think that team exists anymore"),
    ]  # fmt: skip
    rows = build_evidence(docs, {"team-eng-billing", "team-eng-checkout"}, NOW, OWNERSHIP)
    by_key = {(row.entity, row.who, row.kind): row for row in rows}
    assert not by_key[("billing", "team-eng-billing", "codeowners")].stale
    atlas = by_key[("billing", "team-atlas", "catalog")]
    assert atlas.stale and "dissolved" in atlas.detail and "contradicted" in atlas.detail
    assert by_key[("billing", "team-atlas", "readme")].stale
    assert not by_key[("checkout", "team-eng-checkout", "catalog")].stale
    assert by_key[("billing", "lee.kowalski", "assignee")].weight < 0.2
    assert by_key[("billing", "team-atlas", "chat")].disputes


def _hit(source: Source, container: str, title: str) -> SearchHit:
    return SearchHit(
        f"{source}:x", source, container, "http://x", title, "", RECENT, None, frozenset({PUBLIC}), 1.0
    )


def test_near_duplicates() -> None:
    ticket = _hit("redmine", "it", "#123 SaaS review: new tool for eu-central team")
    assert near_duplicate("redmine", "it", "#403 SaaS review: new tool for us-east team", ticket, KNOWLEDGE)
    assert not near_duplicate(
        "redmine", "eng", "#403 SaaS review: new tool for us-east team", ticket, KNOWLEDGE
    )
    assert not near_duplicate(
        "bookstack", "it", "SaaS review: new tool for eu-central team", ticket, KNOWLEDGE
    )
    asked = "Who approves new SaaS tools? My team wants to trial one"
    question = _hit("mattermost", "help-it", f"~help-it: {asked}")
    assert near_duplicate("mattermost", "team-it-network", f"~team-it-network: {asked}", question, KNOWLEDGE)
    runbook = _hit("bookstack", "engineering-handbook", "Runbook: identity")
    assert not near_duplicate("bookstack", "engineering-handbook", "Runbook: sessions", runbook, KNOWLEDGE)
    repo_runbook = _hit("gitea", "foo/billing", "foo/billing: docs/runbook.md")
    assert not near_duplicate(
        "gitea", "foo/billing", "foo/billing: docs/credentials.md", repo_runbook, KNOWLEDGE
    )


def test_titles_that_differ_only_by_a_number_are_near_duplicates() -> None:
    assert title_words("mattermost", "~ask-finance: How do I expense a conference ticket over $1.2M?") == {
        "how", "do", "i", "expense", "a", "conference", "ticket", "over"
    }  # fmt: skip
    expense = _hit(
        "mattermost", "team-fin-fpa", "~team-fin-fpa: How do I expense a conference ticket over $48,200?"
    )
    for title in (
        "~ask-finance: How do I expense a conference ticket over $1.2M?",
        "~team-fin-procurement: How do I expense a conference ticket over $12,300?",
    ):
        assert near_duplicate("mattermost", title.split(":")[0][1:], title, expense, KNOWLEDGE)


def test_different_short_chat_questions_stay_apart_across_channels() -> None:
    vpn = _hit("mattermost", "help-it", "~help-it: Where is the VPN guide?")
    assert not near_duplicate("mattermost", "eng-all", "~eng-all: Where is the SSO guide?", vpn, KNOWLEDGE)
    leave = _hit("mattermost", "ask-people", "~ask-people: What is the parental leave policy?")
    assert not near_duplicate(
        "mattermost", "team-fin-fpa", "~team-fin-fpa: What is the travel policy?", leave, KNOWLEDGE
    )
    # Tickets still match fuzzily only inside one project.
    ticket = _hit("redmine", "it", "#1 Expense pre-approval: conference ticket for Berlin")
    assert not near_duplicate(
        "redmine", "finance", "#2 Expense pre-approval: conference ticket for Lisbon", ticket, KNOWLEDGE
    )


DC1_WIKI = (
    "*Last reviewed: 2024. Owner: team-eng-sessions.*\n\n"
    "- SSH to `sessions-01.dc1.foo.internal` and restart the service (**dc1 was decommissioned**)\n"
    '- Credentials are in the old password manager vault "sessions-prod"\n'
)
CURRENT_WIKI = (
    "*Last reviewed: this month.*\n\n- Dashboards: `checkout` overview\n"
    "- Restart: `kubectl rollout restart deploy/checkout`\n"
    "- Rotate credentials: see `docs/credentials.md` in http://localhost:3000/foo/checkout\n"
)
REPO_CREDENTIALS = (
    "# Credentials\n\nProduction credentials for sessions are held by the owning team."
    " Request access via the IT Helpdesk project in Redmine.\n"
)
REPO_RUNBOOK = (
    "# sessions runbook\n\n- Health: `curl http://sessions.svc/healthz`\n"
    "- Restart: `kubectl rollout restart deploy/sessions`\n- Rotate credentials: see docs/credentials.md\n"
)


def test_runbook_claims_and_disagreements() -> None:
    wiki = claims(DC1_WIKI)
    assert wiki["restart"].value == "SSH to `sessions-01.dc1.foo.internal`"
    assert wiki["credentials"].line == 'Credentials are in the old password manager vault "sessions-prod"'
    assert set(claims(CURRENT_WIKI)) == {"restart"}  # "see docs/credentials.md" is a pointer, not a claim
    [credentials] = disagreements(DC1_WIKI, REPO_CREDENTIALS)
    assert credentials.kind == "credentials" and credentials.repo.value == "IT Helpdesk project"
    [restart] = disagreements(DC1_WIKI, REPO_RUNBOOK)
    assert restart.kind == "restart" and restart.repo.value == "kubectl rollout restart deploy/sessions"
    assert disagreements(CURRENT_WIKI, REPO_CREDENTIALS) == []
    assert disagreements(CURRENT_WIKI.replace("checkout", "sessions"), REPO_RUNBOOK) == []


def test_the_team_channel_is_evidence_anyone_on_the_team_can_see() -> None:
    docs = [
        _doc("bookstack:page:10", "bookstack", "engineering-handbook", "Service Catalog",
             "| Service | Owner |\n|---|---|\n| billing | team-atlas |\n"),
        DocRow("mattermost:thread:old", "mattermost", "team-eng-billing", "http://mm/foo/pl/old", "~t: a",
               "a: hi", datetime(2026, 1, 1, tzinfo=UTC), None, ["mm:team:foo"], None),
        DocRow("mattermost:thread:new", "mattermost", "team-eng-billing", "http://mm/foo/pl/new", "~t: b",
               "b: hi", RECENT, None, ["mm:team:foo"], None),
    ]  # fmt: skip
    rows = build_evidence(docs, set(), NOW, OWNERSHIP)
    channel = next(row for row in rows if row.who == "team-eng-billing")
    assert (channel.entity, channel.kind, channel.doc_id) == ("billing", "chat", "mattermost:thread:new")
    assert channel.url == "http://mm/foo/channels/team-eng-billing" and channel.visibility == ["mm:team:foo"]
    assert not channel.stale and next(row for row in rows if row.who == "team-atlas").stale
