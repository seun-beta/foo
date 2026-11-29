import json
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from foo_coworkers.contracts import PUBLIC, CallContext, Evidence, OwnerClaim, SearchHit
from foo_coworkers.mcp.fakes import FakeAccess, FakeGraph, MemoryAudit, StaticRegistry
from foo_coworkers.mcp.guard import Guard, RefusedError, SecurityChecks
from foo_coworkers.mcp.knowledge_server import KnowledgeTools
from foo_coworkers.mcp.redmine_server import RedmineTools
from foo_coworkers.security import SecretFileError, check_secret_files
from foo_coworkers.security.fakes import MemoryLinks, NoLimits, PassScreen
from foo_coworkers.settings import get_settings
from tests.mcp.conftest import BOT, COWORKER, DM, FakeDirectory, headers, hit, meta
from tests.mcp.test_knowledge_server import FixedIndex
from tests.mcp.test_redmine_server import FakeRedmine

DOC = hit("doc", {PUBLIC}, "bookstack", "it")


class Refuse:
    async def refusal(self, ctx: CallContext) -> str | None:
        return "Refused: limit reached."


class MarkScreen(PassScreen):
    async def hits(self, hits: list[SearchHit]) -> list[SearchHit]:
        return [replace(found, title="screened") for found in hits]

    async def evidence(self, items: tuple[Evidence, ...]) -> tuple[Evidence, ...]:
        return tuple(replace(item, detail="screened") for item in items)


@dataclass
class Parts:
    access: FakeAccess
    audit: MemoryAudit


@pytest.fixture
def env() -> Parts:
    return Parts(FakeAccess(principals={"lee.kowalski": frozenset({PUBLIC})}), MemoryAudit())


def guard(env: Parts, checks: SecurityChecks) -> Guard:
    return Guard(
        secret="test-secret",
        registry=StaticRegistry({BOT: COWORKER}),
        access=env.access,
        denylist=get_settings().denylist,
        directory=FakeDirectory(),
        audit=env.audit,
        security=checks,
    )


async def test_rate_limit_refuses_and_is_audited(env: Parts) -> None:
    tools = KnowledgeTools(
        guard(env, SecurityChecks(Refuse(), PassScreen(), MemoryLinks())),
        FixedIndex([DOC]),
        FakeGraph({}),
        StaticRegistry({}),
        8,
        "eng-all",
    )
    with pytest.raises(RefusedError, match="limit reached"):
        await tools.search_knowledge(headers(), meta(), "refunds")
    [entry] = env.audit.entries
    assert (entry.outcome, entry.detail) == ("refused", "Refused: limit reached.")


async def test_search_results_are_screened_and_their_links_recorded(env: Parts) -> None:
    links = MemoryLinks()
    tools = KnowledgeTools(
        guard(env, SecurityChecks(NoLimits(), MarkScreen(), links)),
        FixedIndex([DOC]),
        FakeGraph({}),
        StaticRegistry({}),
        8,
        "eng-all",
    )
    result = json.loads(await tools.search_knowledge(headers(), meta(), "refunds"))
    assert [found["title"] for found in result["results"]] == ["screened"]
    assert links.recorded == [("search_knowledge", "u" * 26, [DOC.url])]


async def test_get_document_returns_the_screened_text(env: Parts) -> None:
    checks = SecurityChecks(NoLimits(), MarkScreen(), MemoryLinks())
    tools = KnowledgeTools(
        guard(env, checks), FixedIndex([DOC]), FakeGraph({}), StaticRegistry({}), 8, "eng-all"
    )
    assert json.loads(await tools.get_document(headers(), meta(), "doc"))["title"] == "screened"


async def test_ownership_evidence_is_screened_and_recorded(env: Parts) -> None:
    evidence = Evidence("chat", "http://x/thread", "billing owns it", frozenset({PUBLIC}))
    graph = FakeGraph({"billing": [OwnerClaim("billing", "team-billing", (evidence,), 0.5)]})
    links = MemoryLinks()
    tools = KnowledgeTools(
        guard(env, SecurityChecks(NoLimits(), MarkScreen(), links)),
        FixedIndex([]),
        graph,
        StaticRegistry({}),
        8,
        "eng-all",
    )
    result = json.loads(await tools.who_owns(headers(), meta(), "billing"))
    assert result["claims"][0]["evidence"][0]["detail"] == "screened"
    assert links.recorded == [("who_owns", "u" * 26, ["http://x/thread"])]


async def test_a_filed_ticket_link_is_recorded(env: Parts) -> None:
    links = MemoryLinks()
    redmine = FakeRedmine()
    checks = SecurityChecks(NoLimits(), PassScreen(), links)
    tools = RedmineTools(guard(env, checks), get_settings().denylist, redmine, MemoryAudit())
    await tools.create_ticket(headers(), meta(DM), "it", "VPN broken", "after the update")
    [(tool, _, urls)] = links.recorded
    assert tool == "create_ticket"
    assert len(urls) == 1
    assert urls[0].startswith(redmine.url + "/issues/")


async def test_refused_calls_record_no_links(env: Parts) -> None:
    links = MemoryLinks()
    tools = KnowledgeTools(
        guard(env, SecurityChecks(NoLimits(), PassScreen(), links)),
        FixedIndex([DOC]),
        FakeGraph({}),
        StaticRegistry({}),
        8,
        "eng-all",
    )
    with pytest.raises(RefusedError):
        await tools.get_document(headers(), meta(), "missing")
    assert links.recorded == []


async def test_secret_files_must_be_private(tmp_path: Path) -> None:
    secrets = tmp_path / "settings.env"
    secrets.write_text("FOO_X=1")
    secrets.chmod(0o644)
    with pytest.raises(SecretFileError, match="chmod 600"):
        check_secret_files([secrets, tmp_path / "missing.env"])
    secrets.chmod(0o600)
    check_secret_files([secrets])
