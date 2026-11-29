"""Scheduled coworker runs (the Agents plugin has no cron; D-40). The scheduler lists the stale
items itself and posts the report as the coworker's bot: the plugin ignores posts from its own
bots, and a post from any other bot would make that bot the requester. Follow-ups are normal
@mentions in the report's thread. The context is ``CallContext.scheduled``, so only the coworker's
scope and the audience rule (everyone in the channel can read an item) decide what is shown.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

from foo_coworkers import messages
from foo_coworkers.contracts import AccessChecker, CallContext, KnowledgeIndex, SearchHit
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.coworkers.templates import Schedule, Template


def run_key(schedule: Schedule, now: datetime) -> str:
    """The schedule period ``now`` falls in, e.g. ``168h:2954``. One report per period."""
    period = int(now.timestamp()) // (schedule.every_hours * 3600)
    return f"{schedule.every_hours}h:{period}"


def stale_report(hits: list[SearchHit], *, display_name: str) -> str:
    stale = sorted((hit for hit in hits if hit.stale), key=lambda hit: hit.updated_at)
    if not stale:
        return messages.STALE_REPORT_NONE.format(display_name=display_name)
    rows = [
        messages.STALE_REPORT_ROW.format(
            title=hit.title,
            url=hit.url,
            owner=hit.owner or messages.STALE_REPORT_UNKNOWN_OWNER,
            updated_at=hit.updated_at,
            reason=(hit.stale_reason or "").replace("|", "/"),
        )
        for hit in stale
    ]
    intro = messages.STALE_REPORT_INTRO.format(display_name=display_name, count=len(stale))
    return "\n".join([intro, "", messages.STALE_REPORT_TABLE, *rows])


class BotPoster:
    """Posts as a coworker's bot with a token that lives for one post: the admin mints
    it, the post is made, the token is revoked. No bot secret is stored anywhere."""

    def __init__(self, admin: Mattermost) -> None:
        self.admin = admin

    async def post(self, *, bot_user_id: str, team_id: str, channel_id: str, message: str) -> str:
        await self.admin.add_to_channel(bot_user_id, team_id, channel_id)
        token = await self.admin.api(
            "POST", f"/users/{bot_user_id}/tokens", {"description": "scheduled post"}
        )
        bot = self.admin.with_token(token["token"])
        try:
            post = await bot.api("POST", "/posts", {"channel_id": channel_id, "message": message})
        finally:
            await bot.aclose()
            await self.admin.api("POST", "/users/tokens/revoke", {"token_id": token["id"]})
        return str(post["id"])


class Post(Protocol):
    async def __call__(self, *, bot_user_id: str, team_id: str, channel_id: str, message: str) -> str: ...


async def run_scheduled(
    template: Template,
    *,
    index: KnowledgeIndex,
    access: AccessChecker,
    registry: DbCoworkerRegistry,
    channel: dict[str, Any],
    post: Post,
    now: datetime,
) -> str | None:
    schedule = template.schedule
    if schedule is None:
        raise ValueError(f"{template.name} has no schedule")
    config = await registry.by_name(template.name)
    key = run_key(schedule, now)
    if not await registry.claim_run(config.name, key, channel["id"]):
        return None
    ctx = CallContext.scheduled(
        bot_user_id=config.bot_user_id,
        bot_username=config.name,
        channel_id=channel["id"],
        channel_type=channel["type"],
        team_id=channel["team_id"],
    )
    wanted = schedule.title_contains.lower()
    hits = [hit for hit in await index.stale(ctx=ctx, scope=config.scope) if wanted in hit.title.lower()]
    readers = await access.readers(ctx)
    visible = [hit for hit in hits if await access.all_can_read(readers, hit.visibility)]
    message = stale_report(visible, display_name=template.display_name)
    post_id = await post(
        bot_user_id=config.bot_user_id,
        team_id=channel["team_id"],
        channel_id=channel["id"],
        message=message,
    )
    await registry.finish_run(config.name, key, post_id)
    return post_id


async def run_due(
    templates: list[Template],
    *,
    index: KnowledgeIndex,
    access: AccessChecker,
    registry: DbCoworkerRegistry,
    admin: Mattermost,
    poster: BotPoster,
) -> list[str]:
    posted = []
    for template in templates:
        if template.schedule is None:
            continue
        channel = await admin.channel(await admin.team_id(template.schedule.team), template.schedule.channel)
        post_id = await run_scheduled(
            template,
            index=index,
            access=access,
            registry=registry,
            channel=channel,
            post=poster.post,
            now=datetime.now(UTC),
        )
        if post_id:
            posted.append(post_id)
    return posted
