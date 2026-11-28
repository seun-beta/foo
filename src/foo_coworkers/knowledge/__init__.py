"""The knowledge layer (WS-1, "the Glean part"): connectors, the hybrid index, ACL
principals, the ownership graph and live access checks.

Long-lived parts (``KnowledgeServices``: settings, admin clients, connectors, the
embedding model) are made once per process; the parts that query foo-db
(``Knowledge``: index, graph, access) are made per database session:

    services = await KnowledgeServices.open(settings)
    async with sessions() as session:
        knowledge = services.knowledge(session)
        await knowledge.index.search("who owns billing?", ctx=ctx, scope=scope, limit=8)
"""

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
    """The real KnowledgeIndex, OwnershipGraph and AccessChecker over one session."""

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
