"""Who can read what (D-12, D-18).

A user holds ``public``, ``user:<username>`` and every principal the identity crawl
recorded for them. ``AccessChecker`` is the contract implementation: the audience of
a reply comes live from Mattermost; whether the audience can read an item comes from
the memberships table.
"""

from __future__ import annotations

from foo_coworkers.contracts import PUBLIC, CallContext, Visibility
from foo_coworkers.db import fetch_value, fetch_values
from foo_coworkers.knowledge.clients import Clients, mm_pages
from foo_coworkers.knowledge.store import Conn


def principals_of(conn: Conn, username: str) -> set[str]:
    held = fetch_values(conn, "select principal from knowledge.memberships where username = %s", (username,))
    return {PUBLIC, f"user:{username}"} | set(held)


class PgAccessChecker:
    def __init__(self, conn: Conn, clients: Clients) -> None:
        self.conn = conn
        self.mm = clients.mm

    def readers(self, ctx: CallContext) -> set[str]:
        if ctx.channel_type == "D":
            return {ctx.username}
        if ctx.channel_type in ("P", "G"):  # G has no team id; members come from the channel
            users = mm_pages(self.mm, "/users", in_channel=ctx.channel_id, active="true")
        else:
            users = mm_pages(self.mm, "/users", in_team=ctx.team_id, active="true")
        return {user["username"] for user in users if not user.get("is_bot")}  # bots aren't an audience

    def all_can_read(self, readers: set[str], visibility: Visibility) -> bool:
        if PUBLIC in visibility:
            return True
        rest = {username for username in readers if f"user:{username}" not in visibility}
        if not rest:
            return True
        can_read = fetch_value(
            self.conn,
            "select count(distinct username) from knowledge.memberships"
            " where username = any(%s::text[]) and principal = any(%s::text[])",
            (sorted(rest), sorted(visibility)),
        )
        return bool(can_read == len(rest))
