"""What the connectors produce: documents to index and the identity crawl's output."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from foo_coworkers.contracts import Source, Visibility


@dataclass(frozen=True)
class Doc:
    """One indexable item, as fetched from its source."""

    doc_id: str  # "<source>:<kind>:<native id>", e.g. "bookstack:page:37"
    source: Source
    container: str  # book slug, project identifier, "<owner>/<repo>" or channel name
    url: str
    title: str
    body: str
    updated_at: datetime
    owner: str | None
    visibility: Visibility


@dataclass
class Identity:
    """The identity crawl of one source (D-12)."""

    memberships: set[tuple[str, str]] = field(default_factory=set)  # (username, principal)
    groups: set[str] = field(default_factory=set)  # names of teams or channels that exist
