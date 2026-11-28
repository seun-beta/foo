from collections.abc import Callable

import psycopg

from foo_coworkers.contracts import CallContext
from foo_coworkers.security.limits import CallLimiter
from foo_coworkers.settings import CallLimits
from tests.security.conftest import security_settings

Connect = Callable[[], psycopg.Connection[tuple[object, ...]]]


def ctx(user_id: str, bot: str = "bot") -> CallContext:
    return CallContext(user_id, user_id, "chan", "D", "", bot)


def limiter(connect: Connect, user: CallLimits, coworker: CallLimits) -> CallLimiter:
    return CallLimiter(connect, security_settings(user_limits=user, coworker_limits=coworker))


def test_user_minute_limit(db_connect: Connect) -> None:
    limits = limiter(db_connect, CallLimits(minute=2, day=100), CallLimits(minute=100, day=100))
    assert limits.refusal(ctx("lee")) is None
    assert limits.refusal(ctx("lee")) is None
    refusal = limits.refusal(ctx("lee"))
    assert refusal == "Refused: you have reached the limit of 2 tool calls per minute. Try again in a minute."
    assert limits.refusal(ctx("ada")) is None  # another person has their own count


def test_user_day_budget(db_connect: Connect) -> None:
    limits = limiter(db_connect, CallLimits(minute=100, day=1), CallLimits(minute=100, day=100))
    assert limits.refusal(ctx("lee")) is None
    refusal = limits.refusal(ctx("lee"))
    assert refusal is not None
    assert "limit of 1 tool calls per day. Try again tomorrow" in refusal


def test_coworker_limit_across_users(db_connect: Connect) -> None:
    limits = limiter(db_connect, CallLimits(minute=100, day=100), CallLimits(minute=2, day=100))
    assert limits.refusal(ctx("lee")) is None
    assert limits.refusal(ctx("ada")) is None
    refusal = limits.refusal(ctx("sam"))
    assert refusal is not None
    assert refusal.startswith("Refused: this coworker has reached the limit of 2")
    assert limits.refusal(ctx("sam", bot="other-bot")) is None  # another coworker is counted apart
