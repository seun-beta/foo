"""What every write tool does the same way (D-79): check the target is in the coworker's scope
and not restricted, then run the write once per write key (D-35) and reply with a markdown
link to what changed. The tools themselves are registered with the ``ask`` policy, so the
requester has clicked Accept before any of this runs (D-06)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from foo_coworkers import messages
from foo_coworkers.contracts import Source
from foo_coworkers.denylist import Denylist
from foo_coworkers.mcp.audit import WriteClaim
from foo_coworkers.mcp.guard import Call, RefusedError

SCOPE_FIELD: dict[Source, str] = {"bookstack": "spaces", "redmine": "projects", "gitea": "repos"}


class SourceRefusedError(Exception):
    """The source system refused the write (no rights, invalid input). The message is for the model."""


class WriteKeys(Protocol):
    async def claim_write(self, key: str, tool: str, user_id: str) -> WriteClaim: ...
    async def finish_write(self, key: str, result: str) -> None: ...
    async def release_write(self, key: str) -> None: ...


@dataclass(frozen=True)
class Written:
    text: str  # what the model gets back, with a markdown link to the result
    url: str
    doc_id: str  # the changed item's doc id in our index
    detail: str  # for the audit row


def write_key(call: Call) -> str:
    """The same coworker, requester, conversation, tool and arguments give the same key,
    so a retried or repeated call doesn't write twice (D-35)."""
    ctx = call.ctx
    parts = [ctx.bot_user_id, ctx.user_id, ctx.channel_id, call.tool, dict(call.arguments)]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def check_target(call: Call, denylist: Denylist, source: Source, container: str) -> None:
    """Refuse a target outside the coworker's scope (naming what it may use) or restricted."""
    if denylist.blocks(source, container):
        raise RefusedError(messages.TARGET_RESTRICTED.format(container=container))
    scope = call.coworker.scope
    if not scope.allows(source, container):
        allowed = sorted(getattr(scope, SCOPE_FIELD[source])) if source in scope.sources else []
        raise RefusedError(
            messages.TARGET_OUT_OF_SCOPE.format(
                container=container, allowed=", ".join(allowed) or messages.NOTHING
            )
        )


async def write_once(
    call: Call, keys: WriteKeys, system: str, write: Callable[[], Awaitable[Written]]
) -> str:
    key = write_key(call)
    state, previous = await keys.claim_write(key, call.tool, call.ctx.user_id)
    if state == "done":
        call.detail = "repeat of an earlier write"
        return call.reply(messages.ALREADY_DONE.format(previous=previous))
    if state == "running":
        raise RefusedError(messages.WRITE_IN_PROGRESS)
    try:
        written = await write()
    except SourceRefusedError as error:
        await keys.release_write(key)
        raise RefusedError(messages.REFUSED_BY.format(system=system, error=error)) from None
    except BaseException:
        await keys.release_write(key)
        raise
    await keys.finish_write(key, written.text)
    call.detail = written.detail
    call.doc_ids = [written.doc_id]
    call.links = [written.url]
    return call.reply(written.text)
