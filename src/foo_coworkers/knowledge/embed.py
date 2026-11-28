"""Chunking and local embeddings (fastembed, D-07). No data leaves the machine."""

from __future__ import annotations

from typing import Any

from fastembed import TextEmbedding

from foo_coworkers.settings import KnowledgeSettings

DIMENSIONS = 384  # the width of knowledge.chunks.embedding (migration 1xx); checked at start-up


def chunk(title: str, body: str, chunk_chars: int) -> list[str]:
    """Split ``body`` on line breaks into pieces of about ``chunk_chars``, each starting
    with the title so every chunk carries its context."""
    pieces: list[str] = []
    current = ""
    for line in body.splitlines():
        if current and len(current) + len(line) + 1 > chunk_chars:
            pieces.append(current)
            current = ""
        while len(line) > chunk_chars:
            pieces.append(line[:chunk_chars])
            line = line[chunk_chars:]
        current = f"{current}\n{line}" if current else line
    if current.strip():
        pieces.append(current)
    return [f"{title}\n{piece}" for piece in pieces if piece.strip()] or [title]


class Embedder:
    def __init__(self, settings: KnowledgeSettings) -> None:
        self.model = TextEmbedding(settings.embedding_model, cache_dir=str(settings.embedding_cache))
        if self.model.embedding_size != DIMENSIONS:
            raise ValueError(
                f"{settings.embedding_model} makes {self.model.embedding_size}-dimensional vectors;"
                f" the database stores {DIMENSIONS}"
            )
        self.chunk_chars = settings.chunk_chars

    def passages(self, texts: list[str]) -> list[Any]:
        return list(self.model.passage_embed(texts))

    def query(self, text: str) -> Any:
        return next(iter(self.model.query_embed(text)))
