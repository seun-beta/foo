"""The knowledge layer ("the Glean part"): connectors, the hybrid index, ACL principals, the
ownership graph and live access checks. ``KnowledgeServices`` (clients, connectors, the embedding
model) is made once per process; ``Knowledge`` (index, graph, access) per database session."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.knowledge.access import PgAccessChecker
from foo_coworkers.knowledge.clients import Clients
from foo_coworkers.knowledge.connectors import Connectors
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.knowledge.index import PgKnowledgeIndex
from foo_coworkers.knowledge.ownership import PgOwnershipGraph
from foo_coworkers.settings import Settings


@dataclass(frozen=True)
class Knowledge:
    index: PgKnowledgeIndex
    graph: PgOwnershipGraph
    access: PgAccessChecker


@dataclass(frozen=True)
class KnowledgeServices:
    settings: Settings
    clients: Clients
    connectors: Connectors
    embedder: Embedder

    @classmethod
    async def open(cls, settings: Settings, embedder: Embedder | None = None) -> KnowledgeServices:
        """Log in to the four systems and load the embedding model (a few seconds;
        downloads it on first use) unless one is given."""
        clients = await Clients.open(settings)
        return cls(settings, clients, Connectors(clients), embedder or Embedder(settings.knowledge))

    def knowledge(self, session: AsyncSession) -> Knowledge:
        graph = PgOwnershipGraph(session, self.settings.ownership)
        index = PgKnowledgeIndex(
            session, self.embedder, self.connectors.by_source(), graph, self.settings.knowledge
        )
        return Knowledge(index=index, graph=graph, access=PgAccessChecker(session, self.clients))

    async def aclose(self) -> None:
        await self.clients.aclose()
