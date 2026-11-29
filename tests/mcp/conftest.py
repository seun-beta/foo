from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest

from foo_coworkers.contracts import PUBLIC, CoworkerConfig, Principal, Scope, SearchHit, Source
from foo_coworkers.mcp.fakes import FakeAccess, MemoryAudit, StaticRegistry
from foo_coworkers.mcp.guard import Guard
from foo_coworkers.security.fakes import passing_checks
from foo_coworkers.settings import get_settings

SECRET = "test-secret"
LEE, ADA, BOT, OTHER_BOT = "u" * 26, "a" * 26, "b" * 26, "o" * 26
USERNAMES = {LEE: "lee.kowalski", ADA: "ada.ali"}
CHANNELS = {"c" * 26: "team-eng-checkout", "m" * 26: "launch-crew", "p" * 26: "payroll", "h" * 26: "help-it"}
PRIVATE_ENG, PRIVATE_MIXED, PAYROLL, HELP_IT, DM = "c" * 26, "m" * 26, "p" * 26, "h" * 26, "d" * 26

COWORKER = CoworkerConfig(
    name="probe",
    bot_user_id=BOT,
    owner="lee.kowalski",
    scope=Scope(
        sources=frozenset({"bookstack", "redmine", "gitea"}),
        projects=frozenset({"eng", "it", "legal", "people"}),
        repos=frozenset({"foo/billing"}),
    ),
    display_name="Probe",
    routing="Tests.",
    where="anywhere",
)


class FakeDirectory:
    async def username(self, user_id: str) -> str:
        return USERNAMES[user_id]

    async def channel_name(self, channel_id: str) -> str:
        return CHANNELS[channel_id]


def headers(user_id: str = LEE) -> dict[str, str]:
    return {"X-Foo-Mcp-Key": SECRET, "X-Mattermost-UserID": user_id}


def meta(channel_id: str = DM, channel_type: str = "D", user_id: str = LEE, bot: str = BOT) -> dict[str, Any]:
    return {
        "com.mattermost/channel_id": channel_id,
        "com.mattermost/channel_type": channel_type,
        "com.mattermost/team_id": "t" * 26,
        "com.mattermost/bot_user_id": bot,
        "com.mattermost/requesting_user_id": user_id,
    }


def hit(
    doc_id: str, visibility: set[Principal], source: Source = "redmine", container: str = "eng"
) -> SearchHit:
    return SearchHit(
        doc_id=doc_id,
        source=source,
        container=container,
        url=f"http://x/{doc_id}",
        title=doc_id,
        snippet="text about refunds",
        updated_at=datetime(2026, 11, 1, tzinfo=UTC),
        owner=None,
        visibility=frozenset(visibility),
        score=1.0,
    )


@dataclass
class Env:
    guard: Guard
    access: FakeAccess
    audit: MemoryAudit


@pytest.fixture
def env() -> Env:
    access = FakeAccess(
        principals={
            "lee.kowalski": frozenset({PUBLIC, "redmine:project:eng"}),
            "ada.ali": frozenset({PUBLIC}),
            "sam.eng": frozenset({PUBLIC, "redmine:project:eng"}),
        },
        channel_members={
            PRIVATE_ENG: {"lee.kowalski", "sam.eng"},
            PRIVATE_MIXED: {"lee.kowalski", "ada.ali"},
        },
    )
    audit = MemoryAudit()
    return Env(make_guard(access, audit, COWORKER), access, audit)


def make_guard(access: FakeAccess, audit: MemoryAudit, *coworkers: CoworkerConfig) -> Guard:
    return Guard(
        secret=SECRET,
        registry=StaticRegistry({coworker.bot_user_id: coworker for coworker in coworkers}),
        access=access,
        denylist=get_settings().denylist,
        directory=FakeDirectory(),
        audit=audit,
        security=passing_checks(),
    )
