"""Chunking and local embeddings (fastembed, D-07). No data leaves the machine.
The model runs on the CPU, so the async methods run it in a thread."""

from __future__ import annotations

import asyncio
from typing import Any

from fastembed import TextEmbedding

from foo_coworkers.models import EMBEDDING_DIMENSIONS
from foo_coworkers.settings import KnowledgeSettings


def chunk(header: str, body: str, chunk_chars: int) -> list[str]:
    """Split ``body`` on line breaks into pieces of about ``chunk_chars``, each starting
    with ``header`` (where the item lives and its title), so every chunk is embedded and
    keyword-indexed with its context."""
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
    return [f"{header}\n{piece}" for piece in pieces if piece.strip()] or [header]


class Embedder:
    def __init__(self, settings: KnowledgeSettings) -> None:
        self.model = TextEmbedding(settings.embedding_model, cache_dir=str(settings.embedding_cache))
        if self.model.embedding_size != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"{settings.embedding_model} makes {self.model.embedding_size}-dimensional vectors;"
                f" the database stores {EMBEDDING_DIMENSIONS}"
            )
        self.chunk_chars = settings.chunk_chars

    async def passages(self, texts: list[str]) -> list[Any]:
        return await asyncio.to_thread(lambda: list(self.model.passage_embed(texts)))

    async def query(self, text: str) -> Any:
        return await asyncio.to_thread(lambda: next(iter(self.model.query_embed(text))))
