"""One connector per source system (D-11)."""

from __future__ import annotations

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge.clients import Clients
from foo_coworkers.knowledge.connectors.base import Check, Connector
from foo_coworkers.knowledge.connectors.bookstack import BookStack
from foo_coworkers.knowledge.connectors.gitea import Gitea
from foo_coworkers.knowledge.connectors.mattermost import Mattermost
from foo_coworkers.knowledge.connectors.redmine import Redmine

__all__ = ["BookStack", "Check", "Connector", "Connectors", "Gitea", "Mattermost", "Redmine"]


class Connectors:
    """One connector per source. Each caches what it reads once (users, roles, projects,
    channels), so make a new one per crawl or per sync task."""

    def __init__(self, clients: Clients) -> None:
        self.bookstack = BookStack(clients)
        self.redmine = Redmine(clients)
        self.gitea = Gitea(clients)
        self.mattermost = Mattermost(clients)

    def by_source(self) -> dict[Source, Connector]:
        return {
            "bookstack": self.bookstack,
            "redmine": self.redmine,
            "gitea": self.gitea,
            "mattermost": self.mattermost,
        }
