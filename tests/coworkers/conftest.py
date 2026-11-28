from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest

from foo_coworkers.db import migrate
from foo_coworkers.observability import tracing
from tests.test_db import scratch_db  # noqa: F401  # re-exported fixture

Conn = psycopg.Connection[tuple[object, ...]]


@pytest.fixture
def db(scratch_db: Conn) -> Conn:  # noqa: F811
    """A throwaway foo-db database with all migrations applied."""
    migrate(scratch_db)
    return scratch_db


class FakeSpan:
    def __init__(self) -> None:
        self.updates: list[dict[str, Any]] = []
        self.scores: list[dict[str, Any]] = []

    def update(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)

    def score(self, **kwargs: Any) -> None:
        self.scores.append(kwargs)


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any], FakeSpan]]:
    """Replace Langfuse tracing with an in-memory recorder."""
    recorded: list[tuple[str, dict[str, Any], FakeSpan]] = []

    @contextmanager
    def fake_span(name: str, **kwargs: Any) -> Iterator[FakeSpan]:
        span = FakeSpan()
        recorded.append((name, kwargs, span))
        yield span

    monkeypatch.setattr(tracing, "span", fake_span)
    return recorded
