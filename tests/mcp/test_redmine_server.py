from dataclasses import dataclass, field

import pytest

from foo_coworkers.mcp.guard import RefusedError
from foo_coworkers.mcp.redmine_server import RedmineError, RedmineTools
from foo_coworkers.settings import get_settings
from tests.mcp.conftest import HELP_IT, Env, headers, meta


@dataclass
class FakeRedmine:
    url: str = "http://redmine"
    created: list[tuple[str, str, str]] = field(default_factory=list)
    fail_next: bool = False

    async def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int:
        if self.fail_next:
            self.fail_next = False
            raise RedmineError("403")
        self.created.append((as_user, project, subject))
        return 1000 + len(self.created)


def make(env: Env) -> tuple[RedmineTools, FakeRedmine]:
    redmine = FakeRedmine()
    return RedmineTools(env.guard, get_settings().denylist, redmine, env.audit), redmine


async def test_files_as_the_requesting_user_and_audits(env: Env) -> None:
    redmine_tools, redmine = make(env)
    out = await redmine_tools.create_ticket(headers(), meta(HELP_IT, "O"), "it", "VPN broken", "after update")
    assert out == "Filed Ticket #1001: http://redmine/issues/1001"
    assert redmine.created == [("lee.kowalski", "it", "VPN broken")]
    [entry] = env.audit.entries
    assert (entry.tool, entry.outcome, entry.result_doc_ids) == (
        "create_ticket",
        "ok",
        ("redmine:issue:1001",),
    )


async def test_a_repeated_call_does_not_file_twice(env: Env) -> None:
    redmine_tools, redmine = make(env)
    first = await redmine_tools.create_ticket(headers(), meta(), "it", "VPN broken", "after update")
    again = await redmine_tools.create_ticket(headers(), meta(), "it", "VPN broken", "after update")
    assert len(redmine.created) == 1
    assert again.startswith("Already filed: Ticket #1001") and "1001" in first
    await redmine_tools.create_ticket(headers(), meta(), "it", "VPN broken", "different text")
    assert len(redmine.created) == 2


async def test_a_failed_write_can_be_retried(env: Env) -> None:
    redmine_tools, redmine = make(env)
    redmine.fail_next = True
    with pytest.raises(RefusedError, match="Refused by Redmine"):
        await redmine_tools.create_ticket(headers(), meta(), "it", "VPN", "x")
    assert (await redmine_tools.create_ticket(headers(), meta(), "it", "VPN", "x")).startswith("Filed")
    assert [entry.outcome for entry in env.audit.entries] == ["refused", "ok"]


@pytest.mark.parametrize(("project", "reason"), [("people", "restricted"), ("finance", "may not file")])
async def test_refuses_denylisted_or_out_of_scope_projects(env: Env, project: str, reason: str) -> None:
    redmine_tools, redmine = make(env)
    with pytest.raises(RefusedError, match=reason):
        await redmine_tools.create_ticket(headers(), meta(), project, "s", "d")
    assert redmine.created == []


async def test_refuses_without_context(env: Env) -> None:
    redmine_tools, redmine = make(env)
    with pytest.raises(RefusedError, match="no trusted"):
        await redmine_tools.create_ticket(headers(), None, "it", "s", "d")
    assert redmine.created == []
