"""Restricted resources that are never indexed, returned or acted on (D-05).

One list shared by ingestion (knowledge), the MCP servers and the coworker templates.
Only the lead changes it. Names may use shell-style wildcards (``team-exec-*``).

Provenance: the draft wiki policy "Acceptable Use of AI Tools (DRAFT)" names
"payroll, HR cases, security, exec" channels; in the seed those are ``payroll``,
``hr-cases``, ``security-private``, ``exec-private`` and the ``team-exec-*`` channels.
The rest are our recommended extras because they hold the same kinds of data:
``team-fin-payroll``, ``team-people-employee-relations``, the BookStack
People Ops - Confidential book and the Redmine ``security`` and ``people`` projects.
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
    channels=frozenset(
        {
            # named in the draft policy
            "payroll",
            "hr-cases",
            "security-private",
            "exec-private",
            "team-exec-*",
            # our extras
            "team-fin-payroll",
            "team-people-employee-relations",
        }
    ),
    books=frozenset({"people-ops-confidential"}),
    projects=frozenset({"security", "people"}),
    repos=frozenset(),
)
