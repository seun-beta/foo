from dataclasses import dataclass, field
from typing import Any

import pytest

from foo_coworkers.knowledge.connectors.bookstack import Action, Level, _role_can
from foo_coworkers.mcp.bookstack_server import BookStackTools
from foo_coworkers.mcp.guard import RefusedError
from foo_coworkers.settings import get_settings
from tests.mcp.conftest import ADA, Env, headers, meta

PAGE = {
    "id": 5,
    "book_id": 30,
    "chapter_id": 0,
    "name": "VPN",
    "slug": "vpn",
    "draft": False,
    "markdown": "Restart the client. Then restart the client again.",
    "html": "",
}


@dataclass
class FakeWiki:
    url: str = "http://wiki"
    pages: dict[int, Any] = field(default_factory=lambda: {5: PAGE})
    updated: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    created: list[dict[str, Any]] = field(default_factory=list)

    async def page(self, page_id: int) -> Any | None:
        return self.pages.get(page_id)

    async def book_slug(self, book_id: int) -> str:
        return {30: "it", 25: "people-ops-confidential", 18: "finance"}[book_id]

    async def book_id(self, slug: str) -> int | None:
        return {"it": 30, "finance": 18}.get(slug)

    async def chapter_id(self, book_id: int, name: str) -> int | None:
        return 3 if name == "Network" else None

    async def update_page(self, page_id: int, fields: dict[str, Any]) -> None:
        self.updated.append((page_id, fields))

    async def create_page(self, fields: dict[str, Any]) -> Any:
        self.created.append(fields)
        return {"id": 99, "slug": "new-page"}

    def page_url(self, book_slug: str, page_slug: str) -> str:
        return f"{self.url}/books/{book_slug}/page/{page_slug}"


@dataclass
class FakeRights:
    editors: set[str] = field(default_factory=lambda: {"lee.kowalski"})
    asked: list[tuple[str, Action, list[Level]]] = field(default_factory=list)

    async def check(self, doc_id: str, username: str) -> str:
        return "ok"

    async def can(self, username: str, action: Action, levels: list[Level]) -> bool:
        self.asked.append((username, action, levels))
        return username in self.editors


def make(env: Env) -> tuple[BookStackTools, FakeWiki, FakeRights]:
    wiki, rights = FakeWiki(), FakeRights()
    return BookStackTools(env.guard, get_settings().denylist, wiki, rights, env.audit), wiki, rights


async def test_update_page_replaces_exactly_one_match_with_the_requesters_right(env: Env) -> None:
    tools, wiki, rights = make(env)
    out = await tools.update_page(
        headers(), meta(), 5, "Then restart", "Then reinstall", "reinstall fixes it"
    )
    assert wiki.updated == [(5, {"markdown": "Restart the client. Then reinstall the client again."})]
    assert rights.asked == [("lee.kowalski", "update", [("page", 5), ("chapter", 0), ("book", 30)])]
    assert (
        out == "Updated [VPN](http://wiki/books/it/page/vpn): reinstall fixes it. Requested by lee.kowalski."
    )


@pytest.mark.parametrize(("find", "count"), [("restart the client", 1), ("the client", 2), ("nowhere", 0)])
async def test_update_page_needs_exactly_one_match(env: Env, find: str, count: int) -> None:
    tools, wiki, _ = make(env)
    if count == 1:
        await tools.update_page(headers(), meta(), 5, find, "x", "r")
        assert len(wiki.updated) == 1
        return
    with pytest.raises(RefusedError, match=f"appears {count} times"):
        await tools.update_page(headers(), meta(), 5, find, "x", "r")
    assert wiki.updated == []


async def test_update_page_is_refused_without_the_edit_right(env: Env) -> None:
    tools, wiki, _ = make(env)
    with pytest.raises(RefusedError, match="ada.ali may not edit VPN"):
        await tools.update_page(headers(ADA), meta(user_id=ADA), 5, "Then restart", "x", "r")
    assert wiki.updated == []


async def test_update_page_is_refused_in_a_restricted_book(env: Env) -> None:
    tools, wiki, _ = make(env)
    wiki.pages[6] = {**PAGE, "id": 6, "book_id": 25}
    with pytest.raises(RefusedError, match="restricted"):
        await tools.update_page(headers(), meta(), 6, "Then restart", "x", "r")


async def test_create_page_in_a_chapter_checks_the_create_right(env: Env) -> None:
    tools, wiki, rights = make(env)
    out = await tools.create_page(headers(), meta(), "it", "Wi-Fi", "Use the guest network.", "Network")
    assert wiki.created == [{"chapter_id": 3, "name": "Wi-Fi", "markdown": "Use the guest network."}]
    assert rights.asked == [("lee.kowalski", "create", [("chapter", 3), ("book", 30)])]
    assert out == "Created [Wi-Fi](http://wiki/books/it/page/new-page). Requested by lee.kowalski."
    with pytest.raises(RefusedError, match="no chapter 'Nope'"):
        await tools.create_page(headers(), meta(), "it", "x", "y", "Nope")


ROLE = {"id": 2, "permissions": ["page-view-all"]}


def entry(role_id: int | None = None, inheriting: bool = True, **allowed: bool) -> dict[str, Any]:
    actions = {"view": False, "create": False, "update": False, **allowed}
    roles = [{"role_id": role_id, **actions}] if role_id else []
    return {"role_permissions": roles, "fallback_permissions": {"inheriting": inheriting, **actions}}


def test_role_rule_for_update_and_create() -> None:
    assert not _role_can(ROLE, [], "update")  # only page-view-all
    assert _role_can({**ROLE, "permissions": ["page-update-all"]}, [], "update")
    assert _role_can(ROLE, [entry(2, update=True)], "update")  # an entity entry for the role wins
    assert not _role_can({**ROLE, "permissions": ["page-update-all"]}, [entry(2, view=True)], "update")
    assert _role_can(ROLE, [entry(inheriting=False, create=True)], "create")  # everyone else, not inheriting
    assert _role_can(ROLE, [entry(), entry(2, create=True)], "create")  # the nearer entry inherits
