"""Chunking and local embeddings (fastembed, D-07). No data leaves the machine."""

from __future__ import annotations

from typing import Any

from fastembed import TextEmbedding

from foo_coworkers.settings import Settings

CHUNK_CHARS = 1000
DIMENSIONS = 384  # bge-small-en-v1.5; matches knowledge.chunks.embedding


def chunk(title: str, body: str) -> list[str]:
    """Split ``body`` on line breaks into pieces of about CHUNK_CHARS, each starting
    with the title so every chunk carries its context."""
    pieces: list[str] = []
    current = ""
    for line in body.splitlines():
        if current and len(current) + len(line) + 1 > CHUNK_CHARS:
            pieces.append(current)
            current = ""
        while len(line) > CHUNK_CHARS:
            pieces.append(line[:CHUNK_CHARS])
            line = line[CHUNK_CHARS:]
        current = f"{current}\n{line}" if current else line
    if current.strip():
        pieces.append(current)
    return [f"{title}\n{p}" for p in pieces if p.strip()] or [title]


class Embedder:
    def __init__(self, settings: Settings) -> None:
        self.model = TextEmbedding(settings.embedding_model, cache_dir=str(settings.embedding_cache))

    def passages(self, texts: list[str]) -> list[Any]:
        return list(self.model.passage_embed(texts))

    def query(self, text: str) -> Any:
        return next(iter(self.model.query_embed(text)))
