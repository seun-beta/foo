"""The knowledge layer (WS-1, "the Glean part"): connectors, the hybrid index, ACL
principals, the ownership graph and live access checks.

    from foo_coworkers.knowledge import build
    knowledge = build(get_settings())
    knowledge.index.search("who owns billing?", ctx=ctx, scope=scope, limit=8)
    knowledge.graph.who_owns("billing", ctx=ctx)
    knowledge.access.all_can_read(knowledge.access.readers(ctx), hit.visibility)
"""

from __future__ import annotations

from dataclasses import dataclass

import psycopg

from foo_coworkers.knowledge.access import PgAccessChecker
from foo_coworkers.knowledge.clients import Clients
from foo_coworkers.knowledge.connectors import all_connectors
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.knowledge.index import PgKnowledgeIndex
from foo_coworkers.knowledge.ownership import PgOwnershipGraph
from foo_coworkers.knowledge.store import Conn
from foo_coworkers.settings import Settings


@dataclass(frozen=True)
class Knowledge:
    """The real implementations of the contract's KnowledgeIndex, OwnershipGraph and
    AccessChecker, sharing one database connection and one set of admin clients."""

    index: PgKnowledgeIndex
    graph: PgOwnershipGraph
    access: PgAccessChecker
    conn: Conn
    clients: Clients

    def close(self) -> None:
        self.clients.close()
        self.conn.close()


def connect(settings: Settings) -> Conn:
    return psycopg.connect(settings.db_url, autocommit=True)


def build(settings: Settings) -> Knowledge:
    """Connect to foo-db and the four systems and load the embedding model (a few
    seconds; downloads it on first use)."""
    conn = connect(settings)
    clients = Clients(settings)
    graph = PgOwnershipGraph(conn, settings.ownership)
    embedder = Embedder(settings.knowledge)
    index = PgKnowledgeIndex(conn, embedder, all_connectors(clients), graph, settings.knowledge)
    return Knowledge(
        index=index, graph=graph, access=PgAccessChecker(conn, clients), conn=conn, clients=clients
    )
