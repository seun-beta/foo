"""Every table in foo-db (D-29), as SQLAlchemy models. The models are the schema
(D-64): ``python -m foo_coworkers.db create`` makes them.

Schemas: ``knowledge`` (the index, ACLs, ownership, crawl runs), ``audit`` (tool calls,
write keys), ``coworkers`` (the registry, scheduled runs), ``sync`` (the Mattermost
catch-up cursor) and ``security`` (rate limits, returned links, citation checks, the
classifier's cache).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from foo_coworkers.contracts import Source

EMBEDDING_DIMENSIONS = 384  # the width of Chunk.embedding; Embedder refuses a model of another size

SCHEMAS = ("knowledge", "audit", "coworkers", "sync", "security")


class Base(DeclarativeBase):
    type_annotation_map = {
        str: Text,
        int: Integer,
        float: Float,
        bool: Boolean,
        datetime: DateTime(timezone=True),
        list[str]: ARRAY(Text),
        dict[str, Any]: JSONB,
    }


def now_default() -> Any:
    return mapped_column(server_default=func.now())


# --- knowledge (WS-1) ------------------------------------------------------------------


class Document(Base):
    """One indexed item: a BookStack page, a Redmine issue, a Gitea file or pull request,
    a Mattermost thread. ``visibility`` holds principals (D-12), never users."""

    __tablename__ = "documents"
    __table_args__ = (
        Index("documents_visibility", "visibility", postgresql_using="gin"),
        Index("documents_url", "url"),
        {"schema": "knowledge"},
    )

    doc_id: Mapped[str] = mapped_column(primary_key=True)
    source: Mapped[Source] = mapped_column(Text)
    container: Mapped[str]
    url: Mapped[str]
    title: Mapped[str]
    body: Mapped[str]
    updated_at: Mapped[datetime]
    owner: Mapped[str | None]
    visibility: Mapped[list[str]]
    stale: Mapped[bool] = mapped_column(default=False, server_default="false")
    stale_reason: Mapped[str | None]
    inbound_links: Mapped[int] = mapped_column(default=0, server_default="0")
    indexed_at: Mapped[datetime] = now_default()


class Chunk(Base):
    """A piece of a document for hybrid search. Exact vector search: no ANN index at this size."""

    __tablename__ = "chunks"
    __table_args__ = (Index("chunks_tsv", "tsv", postgresql_using="gin"), {"schema": "knowledge"})

    doc_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge.documents.doc_id", ondelete="CASCADE"), primary_key=True
    )
    n: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]
    tsv: Mapped[Any] = mapped_column(TSVECTOR, Computed("to_tsvector('english', text)", persisted=True))
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIMENSIONS))


class Link(Base):
    """A chat thread that links an indexed item. ``disputes``: the thread says it's wrong."""

    __tablename__ = "links"
    __table_args__ = (Index("links_to_doc", "to_doc"), {"schema": "knowledge"})

    from_doc: Mapped[str] = mapped_column(
        ForeignKey("knowledge.documents.doc_id", ondelete="CASCADE"), primary_key=True
    )
    to_doc: Mapped[str] = mapped_column(
        ForeignKey("knowledge.documents.doc_id", ondelete="CASCADE"), primary_key=True
    )
    disputes: Mapped[bool]


class Membership(Base):
    """Person -> principal, from the identity crawl. Replaced per source on each crawl."""

    __tablename__ = "memberships"
    __table_args__ = (Index("memberships_principal", "principal"), {"schema": "knowledge"})

    username: Mapped[str] = mapped_column(primary_key=True)
    principal: Mapped[str] = mapped_column(primary_key=True)


class Group(Base):
    """A group that exists in a source (Gitea team, Mattermost channel): tells dissolved
    teams from real ones and finds a team's channel."""

    __tablename__ = "groups"
    __table_args__ = {"schema": "knowledge"}

    source: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(primary_key=True)


class OwnershipEvidence(Base):
    """One piece of evidence that ``who`` owns ``entity`` (D-13), rebuilt after every crawl."""

    __tablename__ = "ownership_evidence"
    __table_args__ = (Index("ownership_evidence_entity", "entity"), {"schema": "knowledge"})

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entity: Mapped[str]
    who: Mapped[str]
    kind: Mapped[str]
    url: Mapped[str]
    detail: Mapped[str]
    weight: Mapped[float]
    stale: Mapped[bool]
    disputes: Mapped[bool]
    visibility: Mapped[list[str]]
    doc_id: Mapped[str] = mapped_column(ForeignKey("knowledge.documents.doc_id", ondelete="CASCADE"))


class CrawlRun(Base):
    """Crawl health: the last successful run per source is what counts (D-11)."""

    __tablename__ = "crawl_runs"
    __table_args__ = {"schema": "knowledge"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str]
    kind: Mapped[str]
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    ok: Mapped[bool | None]
    stats: Mapped[dict[str, Any] | None]
    error: Mapped[str | None]


# --- audit (WS-2) ----------------------------------------------------------------------


class ToolCall(Base):
    """One row per MCP tool call (D-15, D-39)."""

    __tablename__ = "tool_calls"
    __table_args__ = (
        CheckConstraint("outcome in ('ok', 'refused', 'error')", name="tool_calls_outcome"),
        Index("tool_calls_bot_at", "bot_user_id", "at"),
        Index("tool_calls_user_at", "user_id", "at"),
        {"schema": "audit"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = now_default()
    tool: Mapped[str]
    user_id: Mapped[str]
    username: Mapped[str]
    channel_id: Mapped[str]
    channel_type: Mapped[str]
    team_id: Mapped[str]
    bot_user_id: Mapped[str]
    arguments: Mapped[dict[str, Any]]
    outcome: Mapped[str]
    detail: Mapped[str] = mapped_column(default="", server_default="")
    result_doc_ids: Mapped[list[str]] = mapped_column(default=list, server_default="{}")


class WriteKey(Base):
    """A write that has run (or is running), so a repeat doesn't run it twice (D-06, D-35)."""

    __tablename__ = "write_keys"
    __table_args__ = {"schema": "audit"}

    key: Mapped[str] = mapped_column(primary_key=True)
    tool: Mapped[str]
    user_id: Mapped[str]
    created_at: Mapped[datetime] = now_default()
    result: Mapped[str | None]  # None while the write is still running


# --- coworkers (WS-3) ------------------------------------------------------------------


class Coworker(Base):
    """One provisioned coworker (the registry, D-42)."""

    __tablename__ = "coworkers"
    __table_args__ = {"schema": "coworkers"}

    name: Mapped[str] = mapped_column(primary_key=True)  # also the agent's bot username
    agent_id: Mapped[str] = mapped_column(unique=True)  # Agents plugin agent id
    bot_user_id: Mapped[str] = mapped_column(unique=True)  # Mattermost user id of the bot
    owner: Mapped[str]  # username of the accountable human (D-15)
    scope: Mapped[dict[str, Any]]  # contracts.Scope as lists
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class FormTemplate(Base):
    """A coworker a team made with the ``/coworker`` form (D-71): a base file template plus
    the picks. ``provision`` turns it into a template like the files in ``templates/``."""

    __tablename__ = "form_templates"
    __table_args__ = {"schema": "coworkers"}

    name: Mapped[str] = mapped_column(primary_key=True)  # also the agent's bot username
    base: Mapped[str]  # the file template it starts from (instructions, model, tools, sources)
    display_name: Mapped[str]
    owner: Mapped[str]  # the person who filled in the form (D-15)
    channels: Mapped[list[str]]  # where it can be used; empty: anywhere but restricted channels
    spaces: Mapped[list[str]]  # BookStack book slugs it may search; empty: the whole source
    projects: Mapped[list[str]]  # Redmine project identifiers
    scope_channels: Mapped[list[str]]  # Mattermost channels it may search
    created_at: Mapped[datetime] = now_default()


class ScheduledRun(Base):
    """One scheduled report. The key stops a retry or a second scheduler from posting the
    same period's report twice."""

    __tablename__ = "scheduled_runs"
    __table_args__ = {"schema": "coworkers"}

    coworker: Mapped[str] = mapped_column(ForeignKey("coworkers.coworkers.name"), primary_key=True)
    run_key: Mapped[str] = mapped_column(primary_key=True)  # the schedule period, e.g. "168h:2954"
    channel_id: Mapped[str]
    post_id: Mapped[str | None]  # None until the report is posted
    started_at: Mapped[datetime] = now_default()


# --- sync (WS-6) -----------------------------------------------------------------------


class Cursor(Base):
    """Where the Mattermost catch-up read up to."""

    __tablename__ = "cursors"
    __table_args__ = {"schema": "sync"}

    name: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[datetime]


# --- security (WS-7) -------------------------------------------------------------------


class CallCount(Base):
    """Tool calls per subject in one period (D-59). ``subject``: "user:<id>" or
    "coworker:<bot id>"; ``period``: "minute" or "day"."""

    __tablename__ = "call_counts"
    __table_args__ = (
        CheckConstraint("period in ('minute', 'day')", name="call_counts_period"),
        {"schema": "security"},
    )

    subject: Mapped[str] = mapped_column(primary_key=True)
    period: Mapped[str] = mapped_column(primary_key=True)
    period_start: Mapped[datetime] = mapped_column(primary_key=True)
    calls: Mapped[int]


class ReturnedLink(Base):
    """A link the guard let through to a requester in a conversation (D-60)."""

    __tablename__ = "returned_links"
    __table_args__ = (
        Index("returned_links_conversation", "bot_user_id", "user_id", "channel_id", "at"),
        {"schema": "security"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = now_default()
    tool: Mapped[str]
    bot_user_id: Mapped[str]
    user_id: Mapped[str]
    channel_id: Mapped[str]
    url: Mapped[str]


class CitationCheck(Base):
    """One checked version of a coworker's reply. ``flagged``: links that weren't returned
    to the requester in that conversation (empty when every link checks out)."""

    __tablename__ = "citation_checks"
    __table_args__ = {"schema": "security"}

    post_id: Mapped[str] = mapped_column(primary_key=True)
    message_sha256: Mapped[str] = mapped_column(primary_key=True)
    checked_at: Mapped[datetime] = now_default()
    bot_user_id: Mapped[str]
    user_id: Mapped[str]
    channel_id: Mapped[str]
    links: Mapped[int]
    flagged: Mapped[list[str]]


class Classification(Base):
    """One LLM verdict per screened text and classifier version (D-61, D-62)."""

    __tablename__ = "classifications"
    __table_args__ = {"schema": "security"}

    text_sha256: Mapped[str] = mapped_column(primary_key=True)
    classifier: Mapped[str] = mapped_column(primary_key=True)  # "<model>/<hash of its prompts>"
    doc_id: Mapped[str]  # where the text was first seen
    injection: Mapped[bool]
    sensitive: Mapped[str]  # "none" or a kind: credentials, salary, health, personal
    reason: Mapped[str]
    classified_at: Mapped[datetime] = now_default()
