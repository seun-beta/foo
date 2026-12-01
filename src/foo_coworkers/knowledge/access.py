"""Who can read what (D-12): a user holds ``public``, ``user:<username>`` and every
principal the identity crawl recorded for them (the memberships table)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.contracts import PUBLIC
from foo_coworkers.models import Membership


async def principals_of(session: AsyncSession, username: str) -> set[str]:
    held = await session.scalars(select(Membership.principal).where(Membership.username == username))
    return {PUBLIC, f"user:{username}"} | set(held)
