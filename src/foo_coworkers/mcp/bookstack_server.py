"""The foo-bookstack MCP server (D-82): edit and create wiki pages. BookStack's API can't act as
a user, so the requester's right is checked here with the rule the connector mirrors for
reads (``BookStack.can``) and the write is made with the admin token; who asked is in the
audit row and the reply. Both tools are ``ask`` (D-06) and run once per write key (D-35, D-79).
``update_page`` is a find and replace that must match exactly once, so the Accept card shows
exactly what changes. Mounted in the app at ``/bookstack/mcp``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

import httpx
from fastmcp import Context, FastMCP
from fastmcp.dependencies import CurrentHeaders, Depends

from foo_coworkers import messages, prompts
from foo_coworkers.denylist import Denylist
from foo_coworkers.knowledge.connectors.bookstack import Action, BookStack, Level
from foo_coworkers.mcp import deps
from foo_coworkers.mcp.audit import AuditStore
from foo_coworkers.mcp.guard import Guard, RefusedError
from foo_coworkers.mcp.writes import SourceRefusedError, WriteKeys, Written, check_target, write_once
from foo_coworkers.services import Services
from foo_coworkers.settings import McpSettings

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None
REFUSALS = (403, 404, 422)


class Rights(Protocol):
    async def check(self, doc_id: str, username: str) -> str: ...
    async def can(self, username: str, action: Action, levels: list[Level]) -> bool: ...


class Wiki:
    """BookStack's API with the admin token."""

    def __init__(self, client: httpx.AsyncClient, url: str, settings: McpSettings) -> None:
        self.url = url  # what people open: links are built from it (D-68)
        self._client = client
        self._settings = settings

    async def page(self, page_id: int) -> Any | None:
        return await self._get(f"/pages/{page_id}")

    async def book_slug(self, book_id: int) -> str:
        book = await self._get(f"/books/{book_id}")
        return str(book["slug"])

    async def book_id(self, slug: str) -> int | None:
        found = await self._get("/books", **{"filter[slug]": slug})
        return int(found["data"][0]["id"]) if found["data"] else None

    async def chapter_id(self, book_id: int, name: str) -> int | None:
        found = await self._get("/chapters", **{"filter[book_id]": book_id, "filter[name]": name})
        return int(found["data"][0]["id"]) if found["data"] else None

    async def update_page(self, page_id: int, fields: dict[str, Any]) -> None:
        await self._send("PUT", f"/pages/{page_id}", fields)

    async def create_page(self, fields: dict[str, Any]) -> Any:
        return (await self._send("POST", "/pages", fields)).json()

    def page_url(self, book_slug: str, page_slug: str) -> str:
        return f"{self.url}/books/{book_slug}/page/{page_slug}"

    async def _get(self, path: str, **params: Any) -> Any:
        response = await self._client.get(path, params=params, timeout=self._settings.bookstack_timeout)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def _send(self, method: str, path: str, body: dict[str, Any]) -> httpx.Response:
        response = await self._client.request(
            method, path, json=body, timeout=self._settings.bookstack_timeout
        )
        if response.status_code in REFUSALS:
            raise SourceRefusedError(
                messages.SOURCE_SAID.format(
                    status=response.status_code, body=response.text[: self._settings.source_error_chars]
                )
            )
        response.raise_for_status()
        return response


class Pages(Protocol):
    url: str

    async def page(self, page_id: int) -> Any | None: ...
    async def book_slug(self, book_id: int) -> str: ...
    async def book_id(self, slug: str) -> int | None: ...
    async def chapter_id(self, book_id: int, name: str) -> int | None: ...
    async def update_page(self, page_id: int, fields: dict[str, Any]) -> None: ...
    async def create_page(self, fields: dict[str, Any]) -> Any: ...
    def page_url(self, book_slug: str, page_slug: str) -> str: ...


class BookStackTools:
    def __init__(
        self, guard: Guard, denylist: Denylist, wiki: Pages, rights: Rights, keys: WriteKeys
    ) -> None:
        self._guard = guard
        self._denylist = denylist
        self._wiki = wiki
        self._rights = rights
        self._keys = keys

    async def update_page(
        self, headers: Headers, meta: Meta, page_id: int, find: str, replace: str, reason: str
    ) -> str:
        arguments = {"page_id": page_id, "find": find, "replace": replace, "reason": reason}
        async with self._guard.call("update_page", headers, meta, arguments) as call:
            user = call.ctx.username
            page = await self._wiki.page(page_id)
            if page is None or page["draft"]:
                raise RefusedError(messages.PAGE_NOT_VISIBLE.format(page_id=page_id))
            book = await self._wiki.book_slug(page["book_id"])
            check_target(call, self._denylist, "bookstack", book)
            if await self._rights.check(f"bookstack:page:{page_id}", user) != "ok":
                raise RefusedError(messages.PAGE_NOT_VISIBLE.format(page_id=page_id))
            levels: list[Level] = [
                ("page", page_id),
                ("chapter", page["chapter_id"]),
                ("book", page["book_id"]),
            ]
            if not await self._rights.can(user, "update", levels):
                raise RefusedError(
                    messages.PAGE_NO_RIGHT.format(username=user, action="edit", what=page["name"])
                )
            field = "markdown" if page["markdown"] else "html"
            count = page[field].count(find) if find else 0
            if count != 1:
                raise RefusedError(messages.PAGE_FIND_COUNT.format(count=count))

            async def update() -> Written:
                await self._wiki.update_page(page_id, {field: page[field].replace(find, replace)})
                url = self._wiki.page_url(book, page["slug"])
                text = messages.PAGE_UPDATED.format(name=page["name"], url=url, reason=reason, username=user)
                return Written(text, url, f"bookstack:page:{page_id}", f"edited page {page_id}: {reason}")

            return await write_once(call, self._keys, "BookStack", update)

    async def create_page(
        self, headers: Headers, meta: Meta, book: str, name: str, markdown: str, chapter: str | None
    ) -> str:
        arguments = {"book": book, "name": name, "markdown": markdown, "chapter": chapter}
        async with self._guard.call("create_page", headers, meta, arguments) as call:
            user = call.ctx.username
            check_target(call, self._denylist, "bookstack", book)
            book_id = await self._wiki.book_id(book)
            if book_id is None:
                raise RefusedError(messages.PAGE_UNKNOWN_BOOK.format(book=book))
            chapter_id = None
            if chapter:
                chapter_id = await self._wiki.chapter_id(book_id, chapter)
                if chapter_id is None:
                    raise RefusedError(messages.PAGE_UNKNOWN_CHAPTER.format(chapter=chapter, book=book))
            if not await self._rights.can(user, "create", [("chapter", chapter_id), ("book", book_id)]):
                raise RefusedError(
                    messages.PAGE_NO_RIGHT.format(
                        username=user, action="create pages in", what=chapter or book
                    )
                )
            parent = {"chapter_id": chapter_id} if chapter_id else {"book_id": book_id}

            async def create() -> Written:
                page = await self._wiki.create_page({**parent, "name": name, "markdown": markdown})
                url = self._wiki.page_url(book, page["slug"])
                text = messages.PAGE_CREATED.format(name=name, url=url, username=user)
                return Written(text, url, f"bookstack:page:{page['id']}", f"created page {page['id']}")

            return await write_once(call, self._keys, "BookStack", create)


def bookstack_tools(
    services: Services = Depends(deps.services), guard: Guard = Depends(deps.guard)
) -> BookStackTools:
    settings = services.settings
    clients = services.knowledge.clients
    wiki = Wiki(clients.bookstack, settings.bookstack_url, settings.mcp)
    return BookStackTools(guard, settings.denylist, wiki, BookStack(clients), AuditStore(services.sessions))


def build_server() -> FastMCP:
    server = FastMCP("foo-bookstack", instructions=prompts.text("mcp/bookstack/instructions"))

    @server.tool(description=prompts.text("mcp/bookstack/update_page"))
    async def update_page(
        page_id: int,
        find: str,
        replace: str,
        reason: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: BookStackTools = Depends(bookstack_tools),
    ) -> str:
        return await tools.update_page(headers, deps.tool_meta(ctx), page_id, find, replace, reason)

    @server.tool(description=prompts.text("mcp/bookstack/create_page"))
    async def create_page(
        book: str,
        name: str,
        markdown: str,
        ctx: Context,
        chapter: str | None = None,
        headers: dict[str, str] = CurrentHeaders(),
        tools: BookStackTools = Depends(bookstack_tools),
    ) -> str:
        return await tools.create_page(headers, deps.tool_meta(ctx), book, name, markdown, chapter)

    return server
