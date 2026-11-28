"""Shared types and interfaces that the knowledge layer, the MCP servers and the
coworkers code against. Only the lead changes this file (docs/WORKSTREAMS.md).

Identity: every user is identified by their Mattermost username, which equals their
login in Gitea and Redmine and the local part of their BookStack email.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

# --- Principals and visibility (D-12) -------------------------------------------------

Principal = str
"""Who an item is visible to. One of:
  ``public``                       everyone in the company
  ``user:<username>``              one person
  ``mm:team:<team_id>``            members of a Mattermost team (public channels)
  ``mm:channel:<channel_id>``      members of a Mattermost private channel
  ``bookstack:role:<role_id>``     holders of a BookStack role
  ``redmine:project:<identifier>`` members of a Redmine project
  ``gitea:repo:<owner>/<name>``    people who can read a Gitea repo
"""

PUBLIC: Principal = "public"

Visibility = frozenset[Principal]
"""An item is readable by anyone holding at least one of these principals."""

Source = Literal["bookstack", "redmine", "gitea", "mattermost"]
ChannelType = Literal["D", "G", "P", "O"]
EvidenceKind = Literal["codeowners", "catalog", "readme", "assignee", "chat"]


# --- Who is asking, and where (D-17, D-27) ---------------------------------------------

MCP_SECRET_HEADER = "x-foo-mcp-key"
USER_ID_HEADER = "x-mattermost-userid"
META_PREFIX = "com.mattermost/"
_META_KEYS = ("channel_id", "channel_type", "team_id", "bot_user_id", "requesting_user_id")


class ContextError(Exception):
    """The call has no trusted context. The caller must refuse the request."""


def _trusted_user_id(headers: Mapping[str, str], secret: str) -> str:
    """The requester's Mattermost user id, once the shared secret checks out."""
    lowered = {name.lower(): value for name, value in headers.items()}
    if not secret or not hmac.compare_digest(lowered.get(MCP_SECRET_HEADER, ""), secret):
        raise ContextError("missing or wrong shared secret")
    user_id = lowered.get(USER_ID_HEADER, "")
    if not user_id:
        raise ContextError("missing X-Mattermost-UserID header")
    return user_id


def _meta_values(meta: Mapping[str, Any] | None) -> dict[str, str]:
    """The ``com.mattermost/*`` keys of ``_meta``, all strings, with a known channel type
    and every key present (DMs and group DMs have no team; channels always do)."""
    if not meta:
        raise ContextError("missing _meta conversation context")
    values: dict[str, str] = {}
    for key in _META_KEYS:
        value = meta.get(META_PREFIX + key, "")
        if not isinstance(value, str):
            raise ContextError(f"_meta key {META_PREFIX}{key} is not a string")
        values[key] = value
    channel_type = values["channel_type"]
    if channel_type not in ("D", "G", "P", "O"):
        raise ContextError(f"unknown channel type {channel_type!r}")
    required = [key for key in _META_KEYS if not (key == "team_id" and channel_type in ("D", "G"))]
    for key in required:
        if not values[key]:
            raise ContextError(f"missing _meta key {META_PREFIX}{key}")
    return values


@dataclass(frozen=True)
class CallContext:
    """The requester and the conversation for one tool call.

    For MCP calls, build it with ``from_request``. For scheduled runs (no requester),
    build it with ``scheduled``: the requester is then the coworker's own bot, and only
    the coworker's scope and the audience rule apply (D-17).
    """

    user_id: str
    username: str
    channel_id: str
    channel_type: ChannelType
    team_id: str  # "" for DMs and group DMs (D, G)
    bot_user_id: str

    @property
    def is_scheduled(self) -> bool:
        return self.user_id == self.bot_user_id

    @classmethod
    async def from_request(
        cls,
        headers: Mapping[str, str],
        meta: Mapping[str, Any] | None,
        *,
        secret: str,
        lookup_username: Callable[[str], Awaitable[str]],
    ) -> CallContext:
        """Read the context the patched Agents plugin sends; raise ContextError if any
        part is missing or inconsistent.

        ``headers``: the HTTP request headers. ``meta``: the tool call's ``_meta``.
        ``secret``: the shared secret the plugin sends in ``X-Foo-Mcp-Key``.
        ``lookup_username``: maps a Mattermost user id to a username.
        """
        user_id = _trusted_user_id(headers, secret)
        values = _meta_values(meta)
        if values["requesting_user_id"] != user_id:
            raise ContextError("_meta requesting_user_id does not match X-Mattermost-UserID")
        return cls(
            user_id=user_id,
            username=await lookup_username(user_id),
            channel_id=values["channel_id"],
            channel_type=values["channel_type"],  # type: ignore[arg-type]  # checked in _meta_values
            team_id=values["team_id"],
            bot_user_id=values["bot_user_id"],
        )

    @classmethod
    def scheduled(
        cls, *, bot_user_id: str, bot_username: str, channel_id: str, channel_type: ChannelType, team_id: str
    ) -> CallContext:
        """Context for a scheduled run that posts into ``channel_id``."""
        return cls(
            user_id=bot_user_id,
            username=bot_username,
            channel_id=channel_id,
            channel_type=channel_type,
            team_id=team_id,
            bot_user_id=bot_user_id,
        )


# --- What a coworker may use (D-04) ----------------------------------------------------


@dataclass(frozen=True)
class Scope:
    """Where a coworker may look. A source must be listed in ``sources`` to be used.
    For a listed source, an empty filter set means the whole source; a non-empty one
    limits it to those containers.
    """

    sources: frozenset[Source]
    spaces: frozenset[str] = frozenset()  # BookStack book slugs
    projects: frozenset[str] = frozenset()  # Redmine project identifiers
    repos: frozenset[str] = frozenset()  # Gitea "<owner>/<name>"
    channels: frozenset[str] = frozenset()  # Mattermost channel names

    def allows(self, source: Source, container: str) -> bool:
        if source not in self.sources:
            return False
        limits = {
            "bookstack": self.spaces,
            "redmine": self.projects,
            "gitea": self.repos,
            "mattermost": self.channels,
        }[source]
        return not limits or container in limits


@dataclass(frozen=True)
class CoworkerConfig:
    name: str  # also the agent's bot username, e.g. "policy-helper"
    bot_user_id: str
    owner: str  # username of the accountable human (D-15)
    scope: Scope


# --- What the knowledge layer returns (D-07, D-13, D-14) -------------------------------


@dataclass(frozen=True)
class SearchHit:
    doc_id: str
    source: Source
    container: str  # book slug, project identifier, "<owner>/<repo>" or channel name
    url: str
    title: str
    snippet: str
    updated_at: datetime
    owner: str | None  # username or team that owns the item, if known
    visibility: Visibility
    score: float
    stale: bool = False
    stale_reason: str | None = None
    conflicts_with: tuple[str, ...] = ()  # doc_ids of hits that disagree with this one


@dataclass(frozen=True)
class Conflict:
    topic: str
    hits: tuple[SearchHit, ...]  # the sources that disagree, newest first
    summary: str  # one line describing the disagreement


@dataclass(frozen=True)
class Evidence:
    kind: EvidenceKind
    url: str
    detail: str
    visibility: Visibility  # who may see this evidence (the audience rule applies, D-18)
    stale: bool = False


@dataclass(frozen=True)
class OwnerClaim:
    entity: str  # the service, repo or area asked about
    who: str  # team name or username
    evidence: tuple[Evidence, ...]
    confidence: float  # 0..1, from the weight of the evidence
    channel: str | None = None  # where to route requests for this owner
    stale: bool = False  # true when the claim rests only on stale evidence


# --- Interfaces ------------------------------------------------------------------------


class KnowledgeIndex(Protocol):
    async def search(self, query: str, *, ctx: CallContext, scope: Scope, limit: int) -> list[SearchHit]:
        """At most ``limit`` hits inside ``scope`` that the requester can read (for a scheduled
        ctx, only the scope applies). The audience rule (D-18) is applied by the caller."""
        ...

    async def conflicts(self, topic: str, *, ctx: CallContext, scope: Scope) -> list[Conflict]: ...

    async def stale(self, *, ctx: CallContext, scope: Scope) -> list[SearchHit]:
        """Every stale item inside ``scope`` that the requester can read, oldest first
        (for a scheduled ctx, only the scope applies). Not ranked or capped: a staleness
        report must not depend on search ranking."""
        ...

    async def get_document(self, doc_id: str, *, ctx: CallContext, scope: Scope) -> SearchHit:
        """The full item (``snippet`` holds the whole text). Raises KeyError if it
        doesn't exist, is out of scope or the requester can't read it."""
        ...


class OwnershipGraph(Protocol):
    async def who_owns(self, entity: str, *, ctx: CallContext) -> list[OwnerClaim]:
        """Claims, best first. Several claims mean the evidence disagrees. Evidence the
        requester can't read is left out; the caller applies the audience rule to the
        rest and drops claims left without evidence."""
        ...


class AccessChecker(Protocol):
    async def readers(self, ctx: CallContext) -> set[str]:
        """Usernames who will see the reply (D-18): D = the requester, P/G = channel
        members, O = all members of the team."""
        ...

    async def all_can_read(self, readers: set[str], visibility: Visibility) -> bool:
        """True if every reader holds at least one principal in ``visibility``."""
        ...


class CoworkerRegistry(Protocol):
    async def by_bot_user_id(self, bot_user_id: str) -> CoworkerConfig:
        """Raises KeyError for an unknown bot (the call must then be refused)."""
        ...


@dataclass(frozen=True)
class AuditEntry:
    """One row per tool call (D-15). Written by the MCP servers."""

    tool: str
    ctx: CallContext
    arguments: Mapping[str, Any]
    outcome: Literal["ok", "refused", "error"]
    detail: str = ""
    result_doc_ids: tuple[str, ...] = field(default=())
