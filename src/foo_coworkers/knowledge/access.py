"""Who can read what (D-12, D-18).

A user holds ``public``, ``user:<username>`` and every principal the identity crawl
recorded for them. ``AccessChecker`` is the contract implementation: the audience of
a reply comes live from Mattermost; whether the audience can read an item comes from
the memberships table.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from foo_coworkers.contracts import PUBLIC, CallContext, Visibility
from foo_coworkers.knowledge.clients import Clients, mm_pages
from foo_coworkers.models import Membership


async def principals_of(session: AsyncSession, username: str) -> set[str]:
    held = await session.scalars(select(Membership.principal).where(Membership.username == username))
    return {PUBLIC, f"user:{username}"} | set(held)


class PgAccessChecker:
    def __init__(self, session: AsyncSession, clients: Clients) -> None:
        self.session = session
        self.mm = clients.mm

    async def readers(self, ctx: CallContext) -> set[str]:
        if ctx.channel_type == "D":
            return {ctx.username}
        if ctx.channel_type in ("P", "G"):  # G has no team id; members come from the channel
            users = await mm_pages(self.mm, "/users", in_channel=ctx.channel_id, active="true")
        else:
            users = await mm_pages(self.mm, "/users", in_team=ctx.team_id, active="true")
        return {user["username"] for user in users if not user.get("is_bot")}  # bots aren't an audience

    async def all_can_read(self, readers: set[str], visibility: Visibility) -> bool:
        if PUBLIC in visibility:
            return True
        rest = {username for username in readers if f"user:{username}" not in visibility}
        if not rest:
            return True
        can_read = await self.session.scalar(
            select(func.count(Membership.username.distinct())).where(
                Membership.username.in_(sorted(rest)), Membership.principal.in_(sorted(visibility))
            )
        )
        return bool(can_read == len(rest))
