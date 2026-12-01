"""Mattermost: threads in public and private channels (content), team and private
channel members (identity). Direct and group messages are never crawled.

A public channel can be opened by anyone on its team, so its threads are readable by
``mm:team:<team_id>``; a private channel's by ``mm:channel:<channel_id>``. Posts by
bots (our coworkers among them) are skipped so AI output never becomes a source.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from foo_coworkers.contracts import Source
from foo_coworkers.knowledge import texts
from foo_coworkers.knowledge.clients import MM_PAGE_SIZE, Clients, get, mm_pages
from foo_coworkers.knowledge.connectors.base import GONE, Check
from foo_coworkers.knowledge.model import Doc, Identity


def channel_principal(channel: Any) -> str:
    if channel["type"] == "O":
        return f"mm:team:{channel['team_id']}"
    return f"mm:channel:{channel['id']}"


def _time(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, UTC)


class Mattermost:
    source: Source = "mattermost"

    def __init__(self, clients: Clients) -> None:
        self.http = clients.mm
        self.settings = clients.settings
        self.denylist = clients.settings.denylist
        self._teams: dict[str, str] | None = None
        self._channels: list[Any] | None = None
        self._usernames: dict[str, str] | None = None

    async def teams(self) -> dict[str, str]:
        if self._teams is None:
            self._teams = {team["id"]: team["name"] for team in await mm_pages(self.http, "/teams")}
        return self._teams

    async def channels(self) -> list[Any]:
        if self._channels is None:
            self._channels = [
                channel
                for channel in await mm_pages(self.http, "/channels")
                if channel["type"] in ("O", "P") and not self.denylist.blocks("mattermost", channel["name"])
            ]
        return self._channels

    async def usernames(self) -> dict[str, str]:
        if self._usernames is None:
            self._usernames = {user["id"]: user["username"] for user in await mm_pages(self.http, "/users")}
        return self._usernames

    async def identity(self) -> Identity:
        identity = Identity()
        for team_id in await self.teams():
            for user in await mm_pages(self.http, "/users", in_team=team_id, active="true"):
                identity.memberships.add((user["username"], f"mm:team:{team_id}"))
        for channel in await self.channels():
            identity.groups.add(channel["name"])
            if channel["type"] == "P":
                for user in await mm_pages(self.http, "/users", in_channel=channel["id"], active="true"):
                    identity.memberships.add((user["username"], channel_principal(channel)))
        return identity

    async def documents(self, since: datetime | None) -> AsyncIterator[Doc]:
        for channel in await self.channels():
            if since is None:
                threads = _group_threads(await self._all_posts(channel["id"]))
            else:
                threads = await self._changed_threads(channel["id"], since)
            for root_id, posts in threads.items():
                doc = await self._doc(channel, root_id, posts)
                if doc:
                    yield doc

    async def _all_posts(self, channel_id: str) -> list[Any]:
        posts: list[Any] = []
        page = 0
        while True:
            body = await get(self.http, f"/channels/{channel_id}/posts", page=page, per_page=MM_PAGE_SIZE)
            if not body["order"]:
                return posts
            posts.extend(body["posts"][post_id] for post_id in body["order"])
            page += 1

    async def _changed_threads(self, channel_id: str, since: datetime) -> dict[str, list[Any]]:
        since_ms = int(since.timestamp() * 1000)
        changed = (await get(self.http, f"/channels/{channel_id}/posts", since=since_ms))["posts"].values()
        threads = {}
        for root_id in {post["root_id"] or post["id"] for post in changed}:
            response = await self.http.get(f"/posts/{root_id}/thread")
            if response.status_code == 404:
                continue  # deleted: the full crawl removes it
            response.raise_for_status()
            threads[root_id] = list(response.json()["posts"].values())
        return threads

    async def thread(self, root_id: str) -> Doc | None:
        """One thread as it is now; None if its root is gone or its channel is a DM, a group
        message or restricted."""
        response = await self.http.get(f"/posts/{root_id}/thread")
        if response.status_code in GONE:
            return None
        response.raise_for_status()
        posts = list(response.json()["posts"].values())
        channel = await get(self.http, f"/channels/{posts[0]['channel_id']}")
        if channel["type"] not in ("O", "P") or self.denylist.blocks("mattermost", channel["name"]):
            return None
        return await self._doc(channel, root_id, posts)

    async def channel_members(self, channel_id: str) -> tuple[str, set[str]] | None:
        """A private channel's principal and its members now; None for other channels
        (a public channel's readers are its team)."""
        channel = await get(self.http, f"/channels/{channel_id}")
        if channel["type"] != "P" or self.denylist.blocks("mattermost", channel["name"]):
            return None
        users = await mm_pages(self.http, "/users", in_channel=channel_id, active="true")
        return channel_principal(channel), {user["username"] for user in users}

    async def team_members(self, team_id: str) -> tuple[str, set[str]]:
        users = await mm_pages(self.http, "/users", in_team=team_id, active="true")
        return f"mm:team:{team_id}", {user["username"] for user in users}

    async def _doc(self, channel: Any, root_id: str, posts: list[Any]) -> Doc | None:
        posts = sorted(
            (post for post in posts if not _skipped(post)),
            key=lambda post: post["create_at"],
        )
        if not posts or posts[0]["id"] != root_id:
            return None  # root is a system message, a bot post or deleted
        usernames = await self.usernames()
        lines = [f"{usernames.get(post['user_id'], post['user_id'])}: {post['message']}" for post in posts]
        # update_at: a reply added, edited or deleted bumps the root's, so this only grows
        # (sync never lets older data overwrite newer, D-09).
        updated = max(post["update_at"] for post in posts)
        team = (await self.teams())[channel["team_id"]]
        first_line = posts[0]["message"].splitlines()[0]
        return Doc(
            doc_id=f"mattermost:thread:{root_id}",
            source="mattermost",
            container=channel["name"],
            url=f"{self.settings.mm_url}/{team}/pl/{root_id}",
            title=f"~{channel['name']}: {first_line[: self.settings.knowledge.chat_title_chars]}",
            context=texts.CONTEXT_THREAD.format(
                channel=channel["name"], display_name=channel["display_name"]
            ),
            body="\n".join(lines),
            updated_at=_time(updated),
            owner=usernames.get(posts[0]["user_id"]),
            visibility=frozenset({channel_principal(channel)}),
        )

    async def check(self, doc_id: str, username: str) -> Check:
        response = await self.http.get(f"/posts/{doc_id.rsplit(':', 1)[1]}")
        if response.status_code == 404:
            return "gone"
        response.raise_for_status()
        channel = await get(self.http, f"/channels/{response.json()['channel_id']}")
        if self.denylist.blocks("mattermost", channel["name"]):
            return "gone"
        user = await self.http.get(f"/users/username/{username}")
        if user.status_code == 404:
            return "denied"
        user.raise_for_status()
        user_id = user.json()["id"]
        if channel["type"] == "O":
            member = await self.http.get(f"/teams/{channel['team_id']}/members/{user_id}")
        else:
            member = await self.http.get(f"/channels/{channel['id']}/members/{user_id}")
        if member.status_code != 200 or member.json().get("delete_at", 0):
            return "denied"
        return "ok"


def _skipped(post: Any) -> bool:
    return bool(post["type"]) or post["delete_at"] > 0 or post.get("props", {}).get("from_bot") == "true"


def _group_threads(posts: list[Any]) -> dict[str, list[Any]]:
    threads: dict[str, list[Any]] = defaultdict(list)
    for post in posts:
        threads[post["root_id"] or post["id"]].append(post)
    return threads
