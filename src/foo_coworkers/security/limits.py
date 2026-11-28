"""Rate limits and budgets on tool calls (D-59): per requesting user and per coworker, per
clock minute and per UTC day. Counters live in foo-db's ``security.call_counts``, so every
MCP server process shares them."""

from __future__ import annotations

from typing import Literal

from foo_coworkers.contracts import CallContext
from foo_coworkers.db import fetch_value
from foo_coworkers.mcp.audit import Connect
from foo_coworkers.security.texts import MESSAGES
from foo_coworkers.settings import CallLimits, SecuritySettings

Period = Literal["minute", "day"]
PERIODS: tuple[Period, ...] = ("minute", "day")

COUNT_CALL = (
    "insert into security.call_counts (subject, period, period_start, calls)"
    " values (%s, %s, date_trunc(%s, now(), 'UTC'), 1)"
    " on conflict (subject, period, period_start)"
    " do update set calls = security.call_counts.calls + 1 returning calls"
)


class CallLimiter:
    """Counts each call against the requester's and the coworker's limits."""

    def __init__(self, connect: Connect, settings: SecuritySettings) -> None:
        self._connect = connect
        self._limits = {"user": settings.user_limits, "coworker": settings.coworker_limits}

    def refusal(self, ctx: CallContext) -> str | None:
        """Count this call; the refusal message if it goes over a limit, else None. A refused
        call counts too, so a client that keeps retrying stays refused until the period ends."""
        subjects = {"user": f"user:{ctx.user_id}", "coworker": f"coworker:{ctx.bot_user_id}"}
        with self._connect() as conn:
            for who, subject in subjects.items():
                for period in PERIODS:
                    calls = fetch_value(conn, COUNT_CALL, (subject, period, period))
                    limit = _limit(self._limits[who], period)
                    if calls > limit:
                        return MESSAGES.rate_limited.format(
                            who=MESSAGES.rate_limit_who[who],
                            limit=limit,
                            period=period,
                            retry=MESSAGES.rate_limit_retry[period],
                        )
        return None


def _limit(limits: CallLimits, period: Period) -> int:
    return {"minute": limits.minute, "day": limits.day}[period]
