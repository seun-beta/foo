"""BookStack: pages (content) and roles (identity).

Visibility mirrors BookStack's content permissions: for each role, the nearest
page/chapter/book entry for that role wins, then the nearest non-inheriting
"everyone else" setting, then the role's own ``page-view-all`` permission. Readers
are ``bookstack:role:<id>`` principals; users map by the local part of their email.
The same rule with ``update`` or ``create`` decides whether someone may edit (``can``,
D-82): BookStack's API has no way to act as a user, so the wiki tools check it here.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal

import httpx

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge import texts
from foo_coworkers.knowledge.clients import Clients, bookstack_pages, get
from foo_coworkers.knowledge.connectors.base import GONE, Check
from foo_coworkers.knowledge.model import Doc, Identity

Action = Literal["view", "update", "create"]
Level = tuple[str, int | None]  # ("page" | "chapter" | "book", id), nearest first


class BookStack:
    source: Source = "bookstack"

    def __init__(self, clients: Clients) -> None:
        self.http = clients.bookstack
        self.settings = clients.settings
        self.denylist = clients.settings.denylist
        self.email_domain = clients.settings.knowledge.bookstack_email_domain
        self._permission_cache: dict[tuple[str, int], Any] = {}
        self._usernames: dict[int, str] | None = None
        self._roles: list[Any] | None = None
        self._names: dict[tuple[str, int], str] = {}

    async def usernames(self) -> dict[int, str]:
        if self._usernames is None:
            users = await bookstack_pages(self.http, "/users")
            self._usernames = {
                user["id"]: user["email"].removesuffix(self.email_domain)
                for user in users
                if user["email"].endswith(self.email_domain)
            }
        return self._usernames

    async def roles(self) -> list[Any]:
        if self._roles is None:
            listed = await bookstack_pages(self.http, "/roles")
            self._roles = [await get(self.http, f"/roles/{role['id']}") for role in listed]
        return self._roles

    async def identity(self) -> Identity:
        identity = Identity()
        usernames = await self.usernames()
        for role in await self.roles():
            for user in role["users"]:
                username = usernames.get(user["id"])
                if username:
                    identity.memberships.add((username, f"bookstack:role:{role['id']}"))
        return identity

    async def documents(self, since: datetime | None) -> AsyncIterator[Doc]:
        for page in await bookstack_pages(self.http, "/pages"):
            if page["draft"] or self.denylist.blocks("bookstack", page["book_slug"]):
                continue
            if since and datetime.fromisoformat(page["updated_at"]) <= since:
                continue
            yield await self._doc(await get(self.http, f"/pages/{page['id']}"), page["book_slug"])

    async def page(self, page_id: int) -> Doc | None:
        response = await self.http.get(f"/pages/{page_id}")
        if response.status_code in GONE:
            return None
        response.raise_for_status()
        page = response.json()
        book = await get(self.http, f"/books/{page['book_id']}")
        if page["draft"] or self.denylist.blocks("bookstack", book["slug"]):
            return None
        return await self._doc(page, book["slug"])

    async def book_page_ids(self, book_slug: str) -> list[int]:
        books = (await get(self.http, "/books", **{"filter[slug]": book_slug}))["data"]
        if not books:
            return []
        pages = await bookstack_pages(self.http, "/pages", **{"filter[book_id]": books[0]["id"]})
        return [page["id"] for page in pages]

    async def _doc(self, page: Any, book_slug: str) -> Doc:
        owner = (await self.usernames()).get(page["owned_by"]["id"])
        return Doc(
            doc_id=f"bookstack:page:{page['id']}",
            source="bookstack",
            container=book_slug,
            url=f"{self.settings.bookstack_url}/books/{book_slug}/page/{page['slug']}",
            title=page["name"],
            context=await self._context(page),
            body=page["markdown"] or page["html"],
            updated_at=datetime.fromisoformat(page["updated_at"]),
            owner=owner,
            visibility=await self.visibility(page, self._permission_cache),
        )

    async def _context(self, page: Any) -> str:
        book = await self._name("books", page["book_id"])
        if not page["chapter_id"]:
            return texts.CONTEXT_WIKI.format(book=book)
        return texts.CONTEXT_WIKI_CHAPTER.format(
            book=book, chapter=await self._name("chapters", page["chapter_id"])
        )

    async def _name(self, kind: str, item_id: int) -> str:
        """A book's or chapter's name, fetched once per connector."""
        if (kind, item_id) not in self._names:
            self._names[(kind, item_id)] = (await get(self.http, f"/{kind}/{item_id}"))["name"]
        return self._names[(kind, item_id)]

    async def visibility(self, page: Any, cache: dict[tuple[str, int], Any]) -> frozenset[str]:
        levels = [("page", page["id"]), ("chapter", page["chapter_id"]), ("book", page["book_id"])]
        entries = [await self._permissions(kind, item_id, cache) for kind, item_id in levels if item_id]
        return frozenset(
            f"bookstack:role:{role['id']}" for role in await self.roles() if _role_can(role, entries, "view")
        )

    async def can(self, username: str, action: Action, levels: list[Level]) -> bool:
        """Whether ``username`` may ``action`` at ``levels`` (nearest first), by any of their roles."""
        entries = [await self._permissions(kind, item_id, {}) for kind, item_id in levels if item_id]
        held = await _user_roles(self.http, username + self.email_domain)
        return any(
            _role_can(role, entries, action)
            for role in await self.roles()
            if f"bookstack:role:{role['id']}" in held
        )

    async def _permissions(self, kind: str, item_id: int, cache: dict[tuple[str, int], Any]) -> Any:
        if (kind, item_id) not in cache:
            cache[(kind, item_id)] = await get(self.http, f"/content-permissions/{kind}/{item_id}")
        return cache[(kind, item_id)]

    async def check(self, doc_id: str, username: str) -> Check:
        page_id = int(doc_id.rsplit(":", 1)[1])
        response = await self.http.get(f"/pages/{page_id}")
        if response.status_code == 404:
            return "gone"
        response.raise_for_status()
        page = response.json()
        book = await get(self.http, f"/books/{page['book_id']}")
        if self.denylist.blocks("bookstack", book["slug"]):
            return "gone"
        roles = await _user_roles(self.http, username + self.email_domain)
        return "ok" if roles & await self.visibility(page, {}) else "denied"


def _role_can(role: Any, entries: list[Any], action: Action) -> bool:
    for entry in entries:
        for permission in entry["role_permissions"]:
            if permission["role_id"] == role["id"]:
                return bool(permission[action])
        fallback = entry["fallback_permissions"]
        if not fallback["inheriting"]:
            return bool(fallback[action])
    return f"page-{action}-all" in role["permissions"]


async def _user_roles(http: httpx.AsyncClient, email: str) -> set[str]:
    found = (await get(http, "/users", **{"filter[email]": email}))["data"]
    if not found:
        return set()
    user = await get(http, f"/users/{found[0]['id']}")
    return {f"bookstack:role:{role['id']}" for role in user["roles"]}
