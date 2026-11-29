"""The foo-gitea MCP server (D-80): read files and pull requests live, open draft pull requests
and comment on them, always as the requesting user (admin Basic auth + ``Sudo: <login>``,
D-17), so Gitea's own permissions decide. Reads go through ``Guard.visible`` like search
results (scope, denylist, audience rule with the repo's ``gitea:repo:<repo>`` principal,
screening, links); writes are ``ask`` (D-06) and run once per write key (D-35, D-79).
Mounted in the app at ``/gitea/mcp``.

Why ours and not ``gitea-mcp``: see D-36 and D-80.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

import httpx
from fastmcp import Context, FastMCP
from fastmcp.dependencies import CurrentHeaders, Depends
from pydantic import BaseModel

from foo_coworkers import messages, prompts
from foo_coworkers.contracts import SearchHit
from foo_coworkers.denylist import Denylist
from foo_coworkers.mcp import deps
from foo_coworkers.mcp.audit import AuditStore
from foo_coworkers.mcp.guard import Call, Guard, RefusedError
from foo_coworkers.mcp.writes import (
    SourceRefusedError,
    WriteKeys,
    Written,
    check_target,
    write_key,
    write_once,
)
from foo_coworkers.services import Services
from foo_coworkers.settings import McpSettings

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None
State = Literal["open", "closed", "all"]
REFUSALS = (403, 404, 409, 422)  # no right, not visible, conflict (branch exists), invalid
DRAFT_PREFIX = "WIP: "  # Gitea treats a pull request whose title starts with this as a draft


class FileChange(BaseModel):
    path: str
    content: str  # the file's full new content


@dataclass(frozen=True)
class Pull:
    number: int
    title: str
    author: str
    state: str
    base: str
    head: str
    body: str
    created: datetime
    updated: datetime


class Gitea:
    """Gitea's API as one user: every call sends ``Sudo``."""

    def __init__(self, client: httpx.AsyncClient, url: str, settings: McpSettings) -> None:
        self.url = url  # what people open: links are built from it, not html_url (D-68)
        self._client = client
        self._settings = settings

    async def has_account(self, username: str) -> bool:
        response = await self._client.get(f"/users/{username}", timeout=self._settings.gitea_timeout)
        return response.status_code == 200

    async def default_branch(self, repo: str, *, as_user: str) -> str | None:
        found = await self._get(f"/repos/{repo}", as_user)
        return None if found is None else str(found["default_branch"])

    async def file(self, repo: str, path: str, ref: str, *, as_user: str) -> str | None:
        response = await self._request("GET", f"/repos/{repo}/raw/{path}", as_user, params={"ref": ref})
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.text

    async def file_sha(self, repo: str, path: str, ref: str, *, as_user: str) -> str | None:
        found = await self._get(f"/repos/{repo}/contents/{path}", as_user, ref=ref)
        return None if found is None else str(found["sha"])

    async def pulls(self, repo: str, state: State, limit: int, *, as_user: str) -> list[Pull]:
        found = await self._get(f"/repos/{repo}/pulls", as_user, state=state, sort="oldest", limit=limit)
        return [_pull(item) for item in found or []]

    async def pull(self, repo: str, number: int, *, as_user: str) -> Pull | None:
        found = await self._get(f"/repos/{repo}/pulls/{number}", as_user)
        return None if found is None else _pull(found)

    async def pull_files(self, repo: str, number: int, *, as_user: str) -> list[str]:
        found = await self._get(f"/repos/{repo}/pulls/{number}/files", as_user)
        return [str(item["filename"]) for item in found or []]

    async def pull_diff(self, repo: str, number: int, *, as_user: str) -> str:
        response = await self._request("GET", f"/repos/{repo}/pulls/{number}.diff", as_user)
        response.raise_for_status()
        return response.text

    async def change_files(self, repo: str, body: dict[str, Any], *, as_user: str) -> None:
        await self._send("POST", f"/repos/{repo}/contents", as_user, body)

    async def open_pull(self, repo: str, body: dict[str, Any], *, as_user: str) -> int:
        number: int = (await self._send("POST", f"/repos/{repo}/pulls", as_user, body)).json()["number"]
        return number

    async def comment(self, repo: str, number: int, text: str, *, as_user: str) -> None:
        await self._send("POST", f"/repos/{repo}/issues/{number}/comments", as_user, {"body": text})

    async def _request(
        self, method: str, path: str, as_user: str, *, json: Any = None, params: Any = None
    ) -> httpx.Response:
        return await self._client.request(
            method,
            path,
            headers={"Sudo": as_user},
            json=json,
            params=params,
            timeout=self._settings.gitea_timeout,
        )

    async def _get(self, path: str, as_user: str, **params: Any) -> Any:
        response = await self._request("GET", path, as_user, params=params)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def _send(self, method: str, path: str, as_user: str, body: dict[str, Any]) -> httpx.Response:
        response = await self._request(method, path, as_user, json=body)
        if response.status_code in REFUSALS:
            raise SourceRefusedError(
                messages.SOURCE_SAID.format(
                    status=response.status_code, body=response.text[: self._settings.source_error_chars]
                )
            )
        response.raise_for_status()
        return response


def _pull(item: Any) -> Pull:
    return Pull(
        number=int(item["number"]),
        title=str(item["title"]),
        author=str(item["user"]["login"]),
        state=str(item["state"]),
        base=str(item["base"]["ref"]),
        head=str(item["head"]["ref"]),
        body=str(item["body"] or ""),
        created=datetime.fromisoformat(item["created_at"]),
        updated=datetime.fromisoformat(item["updated_at"]),
    )


class Repos(Protocol):
    url: str

    async def has_account(self, username: str) -> bool: ...
    async def default_branch(self, repo: str, *, as_user: str) -> str | None: ...
    async def file(self, repo: str, path: str, ref: str, *, as_user: str) -> str | None: ...
    async def file_sha(self, repo: str, path: str, ref: str, *, as_user: str) -> str | None: ...
    async def pulls(self, repo: str, state: State, limit: int, *, as_user: str) -> list[Pull]: ...
    async def pull(self, repo: str, number: int, *, as_user: str) -> Pull | None: ...
    async def pull_files(self, repo: str, number: int, *, as_user: str) -> list[str]: ...
    async def pull_diff(self, repo: str, number: int, *, as_user: str) -> str: ...
    async def change_files(self, repo: str, body: dict[str, Any], *, as_user: str) -> None: ...
    async def open_pull(self, repo: str, body: dict[str, Any], *, as_user: str) -> int: ...
    async def comment(self, repo: str, number: int, text: str, *, as_user: str) -> None: ...


class GiteaTools:
    def __init__(
        self, guard: Guard, denylist: Denylist, gitea: Repos, keys: WriteKeys, settings: McpSettings
    ) -> None:
        self._guard = guard
        self._denylist = denylist
        self._gitea = gitea
        self._keys = keys
        self._settings = settings

    async def get_file(self, headers: Headers, meta: Meta, repo: str, path: str) -> str:
        repo = self._full_name(repo)
        async with self._guard.call("get_file", headers, meta, {"repo": repo, "path": path}) as call:
            ref = await self._open_repo(call, repo)
            content = await self._gitea.file(repo, path, ref, as_user=call.ctx.username)
            if content is None:
                raise RefusedError(messages.GITEA_NOT_VISIBLE.format(what=f"{repo}: {path}"))
            url = f"{self._gitea.url}/{repo}/src/branch/{ref}/{path}"
            [shown] = await self._shown(
                call, [self._hit(f"gitea:file:{repo}:{path}", repo, url, path, content)]
            )
            text = shown.snippet[: self._settings.gitea_file_chars]
            if len(shown.snippet) > len(text):
                text += messages.GITEA_TRUNCATED.format(chars=len(text))
            call.doc_ids, call.detail = [shown.doc_id], f"{len(content)} chars"
            return call.reply(
                messages.GITEA_FILE.format(repo=repo, path=path, url=url, ref=ref, content=text)
            )

    async def list_pull_requests(self, headers: Headers, meta: Meta, repo: str, state: State) -> str:
        repo = self._full_name(repo)
        async with self._guard.call(
            "list_pull_requests", headers, meta, {"repo": repo, "state": state}
        ) as call:
            await self._open_repo(call, repo)
            pulls = await self._gitea.pulls(
                repo, state, self._settings.gitea_pulls_listed, as_user=call.ctx.username
            )
            if not pulls:
                url = f"{self._gitea.url}/{repo}/pulls"
                return call.reply(messages.GITEA_NO_PULLS.format(state=state, repo=repo, url=url))
            hits = [
                self._hit(
                    f"gitea:pull:{repo}:{pull.number}",
                    repo,
                    self._pull_url(repo, pull.number),
                    pull.title,
                    "",
                )
                for pull in pulls
            ]
            shown = await self._shown(call, hits)
            rows = [
                messages.GITEA_PULL_ROW.format(
                    number=pull.number,
                    title=hit.title,
                    url=hit.url,
                    author=pull.author,
                    created=pull.created,
                    updated=pull.updated,
                )
                for pull, hit in zip(pulls, shown, strict=True)
            ]
            call.doc_ids, call.detail = [hit.doc_id for hit in shown], f"{len(rows)} pull requests"
            return call.reply("\n".join(rows))

    async def get_pull_request(self, headers: Headers, meta: Meta, repo: str, number: int) -> str:
        repo = self._full_name(repo)
        async with self._guard.call(
            "get_pull_request", headers, meta, {"repo": repo, "number": number}
        ) as call:
            await self._open_repo(call, repo)
            pull = await self._gitea.pull(repo, number, as_user=call.ctx.username)
            if pull is None:
                raise RefusedError(messages.GITEA_NOT_VISIBLE.format(what=f"{repo}#{number}"))
            files = await self._gitea.pull_files(repo, number, as_user=call.ctx.username)
            diff = await self._gitea.pull_diff(repo, number, as_user=call.ctx.username)
            url = self._pull_url(repo, number)
            doc_id = f"gitea:pull:{repo}:{number}"
            hits = [
                self._hit(doc_id, repo, url, pull.title, pull.body),
                self._hit(doc_id, repo, url, "diff", diff),
            ]
            shown, shown_diff = await self._shown(call, hits)
            cut = shown_diff.snippet[: self._settings.gitea_diff_chars]
            if len(shown_diff.snippet) > len(cut):
                cut += messages.GITEA_TRUNCATED.format(chars=len(cut))
            call.doc_ids, call.detail = [doc_id], f"{len(files)} files"
            return call.reply(
                messages.GITEA_PULL.format(
                    repo=repo,
                    number=number,
                    title=shown.title,
                    url=url,
                    author=pull.author,
                    state=pull.state,
                    base=pull.base,
                    head=pull.head,
                    body=shown.snippet,
                    files=", ".join(files),
                    diff=cut,
                )
            )

    async def open_pull_request(
        self, headers: Headers, meta: Meta, repo: str, title: str, body: str, files: list[FileChange]
    ) -> str:
        repo = self._full_name(repo)
        arguments = {
            "repo": repo,
            "title": title,
            "body": body,
            "files": [file.model_dump() for file in files],
        }
        async with self._guard.call("open_pull_request", headers, meta, arguments) as call:
            check_target(call, self._denylist, "gitea", repo)
            base = await self._open_repo(call, repo)
            user = call.ctx.username
            branch = f"coworker/{call.coworker.name}/{write_key(call)[:8]}"

            async def open_pull() -> Written:
                changes = []
                for file in files:
                    change = {"path": file.path, "content": base64.b64encode(file.content.encode()).decode()}
                    sha = await self._gitea.file_sha(repo, file.path, base, as_user=user)
                    changes.append(
                        {**change, "operation": "create"}
                        if sha is None
                        else {**change, "operation": "update", "sha": sha}
                    )
                await self._gitea.change_files(
                    repo,
                    {"branch": base, "new_branch": branch, "message": title, "files": changes},
                    as_user=user,
                )
                draft = DRAFT_PREFIX + title.removeprefix(DRAFT_PREFIX)
                number = await self._gitea.open_pull(
                    repo, {"base": base, "head": branch, "title": draft, "body": body}, as_user=user
                )
                url = self._pull_url(repo, number)
                text = messages.GITEA_PR_OPENED.format(
                    repo=repo, number=number, title=draft, url=url, branch=branch
                )
                return Written(text, url, f"gitea:pull:{repo}:{number}", f"opened {repo}#{number}")

            return await write_once(call, self._keys, "Gitea", open_pull)

    async def comment_on_pull_request(
        self, headers: Headers, meta: Meta, repo: str, number: int, text: str
    ) -> str:
        repo = self._full_name(repo)
        arguments = {"repo": repo, "number": number, "text": text}
        async with self._guard.call("comment_on_pull_request", headers, meta, arguments) as call:
            check_target(call, self._denylist, "gitea", repo)
            await self._open_repo(call, repo)
            if await self._gitea.pull(repo, number, as_user=call.ctx.username) is None:
                raise RefusedError(messages.GITEA_NOT_VISIBLE.format(what=f"{repo}#{number}"))

            async def comment() -> Written:
                await self._gitea.comment(repo, number, text, as_user=call.ctx.username)
                url = self._pull_url(repo, number)
                written = messages.GITEA_COMMENTED.format(repo=repo, number=number, url=url)
                return Written(written, url, f"gitea:pull:{repo}:{number}", f"commented on {repo}#{number}")

            return await write_once(call, self._keys, "Gitea", comment)

    # --- internals ----------------------------------------------------------------

    def _full_name(self, repo: str) -> str:
        return repo if "/" in repo else f"{self._settings.gitea_org}/{repo}"

    def _pull_url(self, repo: str, number: int) -> str:
        return f"{self._gitea.url}/{repo}/pulls/{number}"

    async def _open_repo(self, call: Call, repo: str) -> str:
        """Refuse a repo out of scope, restricted, or invisible to the requester (or one with no
        Gitea account); return its default branch."""
        check_target(call, self._denylist, "gitea", repo)
        if not await self._gitea.has_account(call.ctx.username):
            raise RefusedError(messages.GITEA_NO_ACCOUNT.format(username=call.ctx.username))
        branch = await self._gitea.default_branch(repo, as_user=call.ctx.username)
        if branch is None:
            raise RefusedError(messages.GITEA_NOT_VISIBLE.format(what=repo))
        return branch

    def _hit(self, doc_id: str, repo: str, url: str, title: str, text: str) -> SearchHit:
        return SearchHit(
            doc_id=doc_id,
            source="gitea",
            container=repo,
            url=url,
            title=title,
            snippet=text,
            updated_at=datetime.now(UTC),
            owner=None,
            visibility=frozenset({f"gitea:repo:{repo}"}),
            score=1.0,
        )

    async def _shown(self, call: Call, hits: list[SearchHit]) -> list[SearchHit]:
        """The hits through the guard (audience rule, screening, links): all or nothing."""
        shown, held_back = await self._guard.visible(call, hits)
        if held_back or len(shown) != len(hits):
            raise RefusedError(messages.GITEA_AUDIENCE.format(repo=hits[0].container))
        return shown


def gitea_tools(
    services: Services = Depends(deps.services), guard: Guard = Depends(deps.guard)
) -> GiteaTools:
    settings = services.settings
    gitea = Gitea(services.knowledge.clients.gitea, settings.gitea_url, settings.mcp)
    return GiteaTools(guard, settings.denylist, gitea, AuditStore(services.sessions), settings.mcp)


def build_server() -> FastMCP:
    server = FastMCP("foo-gitea", instructions=prompts.text("mcp/gitea/instructions"))

    @server.tool(description=prompts.text("mcp/gitea/get_file"))
    async def get_file(
        repo: str,
        path: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: GiteaTools = Depends(gitea_tools),
    ) -> str:
        return await tools.get_file(headers, deps.tool_meta(ctx), repo, path)

    @server.tool(description=prompts.text("mcp/gitea/list_pull_requests"))
    async def list_pull_requests(
        repo: str,
        ctx: Context,
        state: State = "open",
        headers: dict[str, str] = CurrentHeaders(),
        tools: GiteaTools = Depends(gitea_tools),
    ) -> str:
        return await tools.list_pull_requests(headers, deps.tool_meta(ctx), repo, state)

    @server.tool(description=prompts.text("mcp/gitea/get_pull_request"))
    async def get_pull_request(
        repo: str,
        number: int,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: GiteaTools = Depends(gitea_tools),
    ) -> str:
        return await tools.get_pull_request(headers, deps.tool_meta(ctx), repo, number)

    @server.tool(description=prompts.text("mcp/gitea/open_pull_request"))
    async def open_pull_request(
        repo: str,
        title: str,
        body: str,
        files: list[FileChange],
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: GiteaTools = Depends(gitea_tools),
    ) -> str:
        return await tools.open_pull_request(headers, deps.tool_meta(ctx), repo, title, body, files)

    @server.tool(description=prompts.text("mcp/gitea/comment_on_pull_request"))
    async def comment_on_pull_request(
        repo: str,
        number: int,
        text: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: GiteaTools = Depends(gitea_tools),
    ) -> str:
        return await tools.comment_on_pull_request(headers, deps.tool_meta(ctx), repo, number, text)

    return server
