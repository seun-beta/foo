"""One connector per source system (D-11)."""

from __future__ import annotations

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge.clients import Clients
from foo_coworkers.knowledge.connectors.base import Check, Connector
from foo_coworkers.knowledge.connectors.bookstack import BookStack
from foo_coworkers.knowledge.connectors.gitea import Gitea
from foo_coworkers.knowledge.connectors.mattermost import Mattermost
from foo_coworkers.knowledge.connectors.redmine import Redmine

__all__ = ["Check", "Connector", "all_connectors"]


def all_connectors(clients: Clients) -> dict[Source, Connector]:
    return {
        "bookstack": BookStack(clients),
        "redmine": Redmine(clients),
        "gitea": Gitea(clients),
        "mattermost": Mattermost(clients),
    }
