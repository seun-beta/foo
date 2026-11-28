"""Restricted resources that are never indexed, returned or acted on (D-05).

One list shared by ingestion (knowledge), the MCP servers and the coworker templates:
``get_settings().denylist``, from the ``denylist`` section of ``settings.yaml`` (where
its provenance is noted). Only the lead changes it. Names may use shell-style wildcards
(``team-exec-*``).
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase

from foo_coworkers.contracts import Source


@dataclass(frozen=True)
class Denylist:
    channels: frozenset[str]  # Mattermost channel names
    books: frozenset[str]  # BookStack book slugs
    projects: frozenset[str]  # Redmine project identifiers
    repos: frozenset[str]  # Gitea "<owner>/<name>"

    def blocks(self, source: Source, container: str) -> bool:
        patterns = {
            "mattermost": self.channels,
            "bookstack": self.books,
            "redmine": self.projects,
            "gitea": self.repos,
        }[source]
        return any(fnmatchcase(container, pattern) for pattern in patterns)
