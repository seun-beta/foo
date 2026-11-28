"""Restricted resources no tool may return or act on (D-05).

The defaults are the channels named in the draft wiki policy "Acceptable Use of AI Tools
(DRAFT)" plus our recommended extras (the People Ops - Confidential book and the Redmine
security and people projects). Names may use shell-style wildcards (``team-exec-*``).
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


DEFAULT_DENYLIST = Denylist(
    channels=frozenset({"payroll", "hr", "security", "exec-private", "team-exec-*"}),
    books=frozenset({"people-ops-confidential"}),
    projects=frozenset({"security", "people"}),
    repos=frozenset(),
)
