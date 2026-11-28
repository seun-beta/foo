"""The security layer (WS-7, D-25): rate limits and budgets, the citation check, prompt
injection and sensitive-data screening. ``build`` wires it for the MCP servers' guard."""

from __future__ import annotations

import stat
from pathlib import Path

from foo_coworkers.db import connect
from foo_coworkers.mcp.guard import SecurityChecks
from foo_coworkers.security.citations import ReturnedLinks
from foo_coworkers.security.limits import CallLimiter
from foo_coworkers.security.screen import Classifications, Classifier, ContentScreen
from foo_coworkers.settings import Settings


class SecretFileError(Exception):
    """A secrets file is readable by other users of this machine."""


def build(settings: Settings) -> SecurityChecks:
    """The guard's security checks. Refuses to start if a secrets file is readable by group
    or others."""
    section = settings.security
    check_secret_files(section.secret_files)
    screen = ContentScreen(
        Classifier(settings.openai_api_key, section), Classifications(connect), section.classifier_workers
    )
    return SecurityChecks(
        limiter=CallLimiter(connect, section),
        screen=screen,
        links=ReturnedLinks(connect, section.citation_window_minutes),
    )


def check_secret_files(paths: list[Path]) -> None:
    """Each existing file must be private to its owner (mode 600 or stricter)."""
    for path in paths:
        if path.exists() and path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise SecretFileError(f"{path} is readable by other users: run chmod 600 {path}")
