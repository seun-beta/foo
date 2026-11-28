"""Shared setup for the security tests."""

from __future__ import annotations

from foo_coworkers.settings import SecuritySettings, get_settings


def security_settings(**changes: object) -> SecuritySettings:
    return get_settings().security.model_copy(update=changes)
