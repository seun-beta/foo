from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from foo_coworkers.observability import tracing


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
