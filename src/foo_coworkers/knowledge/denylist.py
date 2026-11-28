"""Restricted resources (D-05): never indexed, never returned.

The patterns live in settings (admin-owned). Connectors skip denied containers at
ingestion, every crawl purges anything that matches, and the live check before a
citation re-applies the rule. WS-2's servers can call ``is_denied`` too.
"""

from __future__ import annotations

from fnmatch import fnmatchcase

from foo_coworkers.contracts import Source
from foo_coworkers.settings import Settings


def patterns(settings: Settings, source: Source) -> tuple[str, ...]:
    return {
        "mattermost": settings.deny_mattermost_channels,
        "bookstack": settings.deny_bookstack_books,
        "redmine": settings.deny_redmine_projects,
        "gitea": settings.deny_gitea_repos,
    }[source]


def is_denied(settings: Settings, source: Source, container: str) -> bool:
    return any(fnmatchcase(container, p) for p in patterns(settings, source))
