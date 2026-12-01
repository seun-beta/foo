from dataclasses import dataclass, field
from typing import Any

import pytest

from foo_coworkers.mcp.guard import RefusedError
from foo_coworkers.mcp.redmine_server import Issue, RedmineTools
from foo_coworkers.mcp.writes import SourceRefusedError
from foo_coworkers.settings import get_settings
from tests.mcp.conftest import ADA, HELP_IT, Env, headers, meta


@dataclass
class FakeRedmine:
    url: str = "http://redmine"
    created: list[tuple[str, str, str]] = field(default_factory=list)
    updated: list[tuple[int, str, dict[str, Any]]] = field(default_factory=list)
    issues: dict[int, Issue] = field(default_factory=lambda: {7: Issue(7, "VPN broken", "it")})
    fail_next: bool = False

    async def create_issue(self, *, as_user: str, project: str, subject: str, description: str) -> int:
        if self.fail_next:
            self.fail_next = False
            raise SourceRefusedError("403: not allowed")
        self.created.append((as_user, project, subject))
        return 1000 + len(self.created)

    async def project_visible(self, project: str, *, as_user: str) -> bool:
        return as_user == "lee.kowalski"

    async def issue(self, issue_id: int, *, as_user: str) -> Issue | None:
        return self.issues.get(issue_id) if as_user == "lee.kowalski" else None

    async def statuses(self) -> dict[str, int]:
        return {"new": 1, "in progress": 2, "closed": 5}

    async def user_id(self, login: str) -> int | None:
        return {"luca.petrov": 42}.get(login)

    async def update_issue(self, issue_id: int, *, as_user: str, fields: dict[str, Any]) -> None:
        self.updated.append((issue_id, as_user, fields))


def make(env: Env) -> tuple[RedmineTools, FakeRedmine]:
    redmine = FakeRedmine()
    return RedmineTools(env.guard, get_settings().denylist, redmine, env.audit), redmine


async def test_files_as_the_requesting_user_with_a_markdown_link_and_audits(env: Env) -> None:
    redmine_tools, redmine = make(env)
    out = await redmine_tools.create_ticket(headers(), meta(HELP_IT, "O"), "it", "VPN broken", "after update")
    assert out == "Filed [#1001 VPN broken](http://redmine/issues/1001)."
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
    assert again.startswith("Already done: Filed [#1001") and "1001" in first
    await redmine_tools.create_ticket(headers(), meta(), "it", "VPN broken", "different text")
    assert len(redmine.created) == 2


async def test_a_failed_write_can_be_retried(env: Env) -> None:
    redmine_tools, redmine = make(env)
    redmine.fail_next = True
    with pytest.raises(RefusedError, match="Refused by Redmine: 403"):
        await redmine_tools.create_ticket(headers(), meta(), "it", "VPN", "x")
    assert (await redmine_tools.create_ticket(headers(), meta(), "it", "VPN", "x")).startswith("Filed")
    assert [entry.outcome for entry in env.audit.entries] == ["refused", "ok"]


@pytest.mark.parametrize(
    ("project", "reason"), [("people", "restricted"), ("finance", "may act in: eng, it")]
)
async def test_refuses_denylisted_or_out_of_scope_projects(env: Env, project: str, reason: str) -> None:
    redmine_tools, redmine = make(env)
    with pytest.raises(RefusedError, match=reason):
        await redmine_tools.create_ticket(headers(), meta(), project, "s", "d")
    assert redmine.created == []


async def test_refuses_a_project_the_requester_cannot_see(env: Env) -> None:
    redmine_tools, redmine = make(env)
    with pytest.raises(RefusedError, match="project 'it' doesn't exist or you can't see it"):
        await redmine_tools.create_ticket(headers(ADA), meta(user_id=ADA), "it", "s", "d")
    assert redmine.created == []


async def test_refuses_without_context(env: Env) -> None:
    redmine_tools, redmine = make(env)
    with pytest.raises(RefusedError, match="no trusted"):
        await redmine_tools.create_ticket(headers(), None, "it", "s", "d")
    assert redmine.created == []


async def test_update_maps_status_and_assignee_and_links_the_ticket(env: Env) -> None:
    redmine_tools, redmine = make(env)
    out = await redmine_tools.update_ticket(
        headers(), meta(), 7, "Reinstalled the client", "Closed", "luca.petrov"
    )
    assert redmine.updated == [
        (7, "lee.kowalski", {"notes": "Reinstalled the client", "status_id": 5, "assigned_to_id": 42})
    ]
    assert out == (
        "Updated [#7 VPN broken](http://redmine/issues/7): added a comment, status Closed, "
        "assigned to luca.petrov."
    )


@pytest.mark.parametrize(
    ("issue_id", "notes", "status", "assignee", "reason"),
    [
        (7, None, None, None, "give a comment"),
        (8, "x", None, None, "can't see it"),  # doesn't exist, or the requester can't see it
        (7, None, "Done-ish", None, "Statuses: closed, in progress, new"),
        (7, None, None, "nobody", "no Redmine user"),
    ],
)
async def test_update_refuses_what_it_cannot_do(
    env: Env, issue_id: int, notes: str | None, status: str | None, assignee: str | None, reason: str
) -> None:
    redmine_tools, redmine = make(env)
    with pytest.raises(RefusedError, match=reason):
        await redmine_tools.update_ticket(headers(), meta(), issue_id, notes, status, assignee)
    assert redmine.updated == []


async def test_update_refuses_a_ticket_in_a_project_out_of_scope(env: Env) -> None:
    redmine_tools, redmine = make(env)
    redmine.issues[9] = Issue(9, "Invoice", "finance")
    with pytest.raises(RefusedError, match="may not act in 'finance'"):
        await redmine_tools.update_ticket(headers(), meta(), 9, "note", None, None)
    assert redmine.updated == []
