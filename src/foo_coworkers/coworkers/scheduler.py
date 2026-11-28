"""Scheduled coworker runs (the Agents plugin has no cron, D-19 gap; choice in D-40).

The scheduler lists the stale items itself and posts the report as the coworker's
own bot. It does not ask the plugin to run an agent turn: the plugin ignores posts from
its own agent bots, and a post from any other bot would make that bot the requester
(see D-40). People ask follow-up questions by @mentioning the coworker in the report's
thread, which the plugin handles as a normal conversation.

The run uses ``CallContext.scheduled``: the requester is the coworker's bot, so only
the coworker's scope and the audience rule (D-18, everyone in the target channel must
be able to read an item) decide what the report shows.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from foo_coworkers.contracts import AccessChecker, CallContext, KnowledgeIndex, SearchHit
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.coworkers.templates import Schedule, Template
from foo_coworkers.observability import tracing

POLL_SECONDS = 60


def run_key(schedule: Schedule, now: datetime) -> str:
    """The schedule period ``now`` falls in, e.g. ``168h:2954``. One report per period."""
    period = int(now.timestamp()) // (schedule.every_hours * 3600)
    return f"{schedule.every_hours}h:{period}"


def stale_report(hits: list[SearchHit], *, display_name: str) -> str:
    """The message the coworker posts: stale items, oldest first."""
    stale = sorted((h for h in hits if h.stale), key=lambda h: h.updated_at)
    if not stale:
        return f"**{display_name}: weekly runbook check.** No stale runbooks found."
    lines = [
        f"**{display_name}: weekly runbook check.** {len(stale)} runbook(s) look stale. "
        "Owners, please review and update them. Reply in this thread and @mention me "
        "to compare a page with the repo's docs/runbook.md.",
        "",
        "| Runbook | Owner | Last updated | Why it looks stale |",
        "|---|---|---|---|",
    ]
    for h in stale:
        reason = (h.stale_reason or "").replace("|", "/")
        lines.append(
            f"| [{h.title}]({h.url}) | {h.owner or 'unknown'} | {h.updated_at:%Y-%m-%d} | {reason} |"
        )
    return "\n".join(lines)


class BotPoster:
    """Posts as a coworker's bot with a token that lives for one post: the admin mints
    it, the post is made, the token is revoked. No bot secret is stored anywhere."""

    def __init__(self, admin: Mattermost, mm_url: str) -> None:
        self.admin = admin
        self.mm_url = mm_url

    def post(self, *, bot_user_id: str, team_id: str, channel_id: str, message: str) -> str:
        # Agent bots start with no team; a channel member must be a team member first.
        self.admin.api("POST", f"/teams/{team_id}/members", {"team_id": team_id, "user_id": bot_user_id})
        self.admin.api("POST", f"/channels/{channel_id}/members", {"user_id": bot_user_id})
        token = self.admin.api("POST", f"/users/{bot_user_id}/tokens", {"description": "scheduled post"})
        bot = Mattermost(self.mm_url, token["token"])
        try:
            post = bot.api("POST", "/posts", {"channel_id": channel_id, "message": message})
        finally:
            bot.close()
            self.admin.api("POST", "/users/tokens/revoke", {"token_id": token["id"]})
        return str(post["id"])


class Post(Protocol):
    """``BotPoster.post``, or a fake in tests."""

    def __call__(self, *, bot_user_id: str, team_id: str, channel_id: str, message: str) -> str: ...


def run_scheduled(
    template: Template,
    *,
    index: KnowledgeIndex,
    access: AccessChecker,
    registry: DbCoworkerRegistry,
    channel: dict[str, Any],
    post: Post,
    now: datetime,
) -> str | None:
    """Post this period's report unless it was already posted. Returns the post id, or
    None if there was nothing to do."""
    schedule = template.schedule
    if schedule is None:
        raise ValueError(f"{template.name} has no schedule")
    config = registry.by_name(template.name)
    key = run_key(schedule, now)
    if not registry.claim_run(config.name, key, channel["id"]):
        return None
    ctx = CallContext.scheduled(
        bot_user_id=config.bot_user_id,
        bot_username=config.name,
        channel_id=channel["id"],
        channel_type=channel["type"],
        team_id=channel["team_id"],
    )
    with tracing.span(
        f"scheduled:{config.name}",
        ctx=ctx,
        input={"title_contains": schedule.title_contains, "channel": schedule.channel, "run_key": key},
        metadata={"coworker": config.name, "owner": config.owner, "trigger": "schedule"},
    ) as span:
        wanted = schedule.title_contains.lower()
        hits = [h for h in index.stale(ctx=ctx, scope=config.scope) if wanted in h.title.lower()]
        readers = access.readers(ctx)
        visible = [h for h in hits if access.all_can_read(readers, h.visibility)]
        message = stale_report(visible, display_name=template.display_name)
        post_id = post(
            bot_user_id=config.bot_user_id,
            team_id=channel["team_id"],
            channel_id=channel["id"],
            message=message,
        )
        span.update(
            output={"post_id": post_id, "message": message},
            metadata={"hits": len(hits), "visible": len(visible), "stale": sum(h.stale for h in visible)},
        )
    registry.finish_run(config.name, key, post_id)
    return post_id


def run_due(
    templates: list[Template],
    *,
    index: KnowledgeIndex,
    access: AccessChecker,
    registry: DbCoworkerRegistry,
    admin: Mattermost,
    poster: BotPoster,
) -> list[str]:
    """Run every scheduled template whose current period has no report yet."""
    posted = []
    for t in templates:
        if t.schedule is None:
            continue
        channel = admin.channel(admin.team_id(t.schedule.team), t.schedule.channel)
        post_id = run_scheduled(
            t,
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


def loop(run: Callable[[], list[str]]) -> None:
    """Call ``run`` every minute, forever. One scheduler process at a time: the run key
    stops repeats after a restart, not two schedulers racing."""
    while True:
        for post_id in run():
            print("posted", post_id, flush=True)
        time.sleep(POLL_SECONDS)
