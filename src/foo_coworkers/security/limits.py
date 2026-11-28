"""Rate limits and budgets on tool calls (D-59): per requesting user and per coworker, per
clock minute and per UTC day. Counters live in foo-db's ``security.call_counts``, so every
process shares them."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert

from foo_coworkers.contracts import CallContext
from foo_coworkers.db import Sessions
from foo_coworkers.models import CallCount
from foo_coworkers.security.texts import MESSAGES
from foo_coworkers.settings import CallLimits, SecuritySettings

Period = Literal["minute", "day"]
PERIODS: tuple[Period, ...] = ("minute", "day")


def count_call(subject: str, period: Period):  # type: ignore[no-untyped-def]  # an INSERT ... RETURNING
    """Add one call to ``subject``'s count for the current ``period``; returns the new count."""
    added = insert(CallCount).values(
        subject=subject, period=period, period_start=func.date_trunc(period, func.now(), "UTC"), calls=1
    )
    return added.on_conflict_do_update(
        index_elements=[CallCount.subject, CallCount.period, CallCount.period_start],
        set_={"calls": CallCount.calls + 1},
    ).returning(CallCount.calls)


class CallLimiter:
    """Counts each call against the requester's and the coworker's limits."""

    def __init__(self, sessions: Sessions, settings: SecuritySettings) -> None:
        self._sessions = sessions
        self._limits = {"user": settings.user_limits, "coworker": settings.coworker_limits}

    async def refusal(self, ctx: CallContext) -> str | None:
        """Count this call; the refusal message if it goes over a limit, else None. A refused
        call counts too, so a client that keeps retrying stays refused until the period ends."""
        subjects = {"user": f"user:{ctx.user_id}", "coworker": f"coworker:{ctx.bot_user_id}"}
        async with self._sessions() as session, session.begin():
            for who, subject in subjects.items():
                for period in PERIODS:
                    calls = await session.scalar(count_call(subject, period))
                    limit = _limit(self._limits[who], period)
                    if calls is not None and calls > limit:
                        return MESSAGES.rate_limited.format(
                            who=MESSAGES.rate_limit_who[who],
                            limit=limit,
                            period=period,
                            retry=MESSAGES.rate_limit_retry[period],
                        )
        return None


def _limit(limits: CallLimits, period: Period) -> int:
    return {"minute": limits.minute, "day": limits.day}[period]
