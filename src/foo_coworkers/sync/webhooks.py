"""What each source's webhook says, turned into events (D-08, D-09): verify the
signature or shared secret, then name the changed item. Events never carry content:
the worker fetches the item's current state.

- Gitea: ``X-Gitea-Signature`` = hex HMAC-SHA256 of the body; the event in ``X-Gitea-Event``.
- Redmine 7: ``X-Redmine-Signature-256`` = ``sha256=`` + hex HMAC-SHA256 of the body.
- BookStack: no signing, so the secret is in the hook's URL (``?token=``).
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from foo_coworkers.contracts import Source

BOOK_SLUG = re.compile(r"/books/([^/?#]+)")


@dataclass(frozen=True)
class NewEvent:
    source: Source
    item_type: str
    item_id: str
    op: str


def hmac_hex(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def gitea_verified(headers: Mapping[str, str], query: Mapping[str, str], body: bytes, secret: str) -> bool:
    return hmac.compare_digest(headers.get("X-Gitea-Signature", ""), hmac_hex(secret, body))


def redmine_verified(headers: Mapping[str, str], query: Mapping[str, str], body: bytes, secret: str) -> bool:
    expected = "sha256=" + hmac_hex(secret, body)
    return hmac.compare_digest(headers.get("X-Redmine-Signature-256", ""), expected)


def bookstack_verified(
    headers: Mapping[str, str], query: Mapping[str, str], body: bytes, secret: str
) -> bool:
    return hmac.compare_digest(query.get("token", ""), secret)


# --- Gitea ---------------------------------------------------------------------------


def gitea_repo(payload: Any) -> list[NewEvent]:
    """A push or a repository event: re-read the repo's indexed files."""
    action = payload.get("action", "push")
    return [NewEvent("gitea", "repo", payload["repository"]["full_name"], action)]


def gitea_pull(payload: Any) -> list[NewEvent]:
    item_id = f"{payload['repository']['full_name']}:{payload['pull_request']['number']}"
    return [NewEvent("gitea", "pull", item_id, payload["action"])]


def gitea_comment(payload: Any) -> list[NewEvent]:
    """Comments on pull requests (Gitea issues are not indexed)."""
    issue = payload["issue"]
    if not issue.get("pull_request"):
        return []
    item_id = f"{payload['repository']['full_name']}:{issue['number']}"
    return [NewEvent("gitea", "pull", item_id, f"comment {payload['action']}")]


GITEA_EVENTS: dict[str, Callable[[Any], list[NewEvent]]] = {
    "push": gitea_repo,
    "repository": gitea_repo,
    "pull_request": gitea_pull,
    "issue_comment": gitea_comment,
}
"""``X-Gitea-Event`` -> events; also the events the org hook subscribes to."""


def gitea_events(headers: Mapping[str, str], payload: Any) -> list[NewEvent]:
    parse = GITEA_EVENTS.get(headers.get("X-Gitea-Event", ""))
    return parse(payload) if parse else []


# --- Redmine -------------------------------------------------------------------------

REDMINE_EVENTS = ("issue.created", "issue.updated", "issue.deleted")
"""What the Redmine hook subscribes to (comments arrive as ``issue.updated``)."""


def redmine_events(headers: Mapping[str, str], payload: Any) -> list[NewEvent]:
    if payload["type"] not in REDMINE_EVENTS:
        return []
    return [NewEvent("redmine", "issue", str(payload["data"]["issue"]["id"]), payload["type"])]


# --- BookStack -----------------------------------------------------------------------

BOOKSTACK_CONTENT_EVENTS = (
    "page_create",
    "page_update",
    "page_delete",
    "page_restore",
    "page_move",
    "chapter_move",
    "chapter_delete",
    "book_update",
    "book_delete",
    "permissions_update",
)
"""Events about content: the item is the page or, for a chapter or book, the book."""

BOOKSTACK_IDENTITY_EVENTS = (
    "role_create",
    "role_update",
    "role_delete",
    "user_create",
    "user_update",
    "user_delete",
)
"""Events that change who holds which role: the worker re-reads BookStack's identity."""


def bookstack_page(payload: Any) -> NewEvent:
    return NewEvent("bookstack", "page", str(payload["related_item"]["id"]), payload["event"])


def bookstack_book(payload: Any) -> NewEvent:
    """A chapter or book: the worker re-checks every page of the book, found by its slug
    (the container of its indexed pages)."""
    match = BOOK_SLUG.search(payload["url"])
    if match is None:
        raise ValueError(f"no book in {payload['url']!r}")
    return NewEvent("bookstack", "book", match.group(1), payload["event"])


BOOKSTACK_RELATED: dict[str, Callable[[Any], NewEvent]] = {
    "page": bookstack_page,
    "chapter": bookstack_book,
    "book": bookstack_book,
}
"""``related_item.type`` of a content event -> its event (shelves are not indexed)."""


def bookstack_events(headers: Mapping[str, str], payload: Any) -> list[NewEvent]:
    if payload["event"] in BOOKSTACK_IDENTITY_EVENTS:
        return [NewEvent("bookstack", "identity", "bookstack", payload["event"])]
    if payload["event"] not in BOOKSTACK_CONTENT_EVENTS:
        return []
    parse = BOOKSTACK_RELATED.get(payload["related_item"].get("type", ""))
    return [parse(payload)] if parse else []


@dataclass(frozen=True)
class Hook:
    verified: Callable[[Mapping[str, str], Mapping[str, str], bytes, str], bool]
    events: Callable[[Mapping[str, str], Any], list[NewEvent]]


HOOKS: dict[str, Hook] = {
    "gitea": Hook(gitea_verified, gitea_events),
    "redmine": Hook(redmine_verified, redmine_events),
    "bookstack": Hook(bookstack_verified, bookstack_events),
}
"""Receiver path ``/hooks/<source>`` -> how to verify and read its webhooks."""
