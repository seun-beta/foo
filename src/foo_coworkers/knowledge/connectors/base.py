"""What every connector provides (D-11): identity, documents, and the live check."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal, Protocol

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge.model import Doc, Identity

Check = Literal["ok", "denied", "gone"]
"""Result of a live check: readable, not readable by this user, or no longer exists
(deleted, or now restricted by the denylist) and must leave the index."""


GONE = (403, 404)
"""HTTP statuses that mean an item is gone for the admin fetching it one by one (sync):
deleted, or no longer readable at all."""


class Connector(Protocol):
    source: Source

    async def identity(self) -> Identity:
        """Every membership and group in the source, as of now."""
        ...

    def documents(self, since: datetime | None) -> AsyncIterator[Doc]:
        """Everything (``since=None``) or what changed after ``since``. Never yields
        restricted (denylisted) content."""
        ...

    async def check(self, doc_id: str, username: str | None) -> Check:
        """Ask the source, now, whether the item exists and ``username`` can read it.
        ``username=None`` checks existence only (scheduled runs)."""
        ...
