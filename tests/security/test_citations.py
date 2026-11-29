import json
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.db import Sessions
from foo_coworkers.models import CitationCheck, ReturnedLink
from foo_coworkers.security.citations import Reply, ReturnedLinks, links_in, unreturned
from foo_coworkers.security.listener import FLAG_PROP, REQUESTER_PROP, AdminReader, CitationChecker, reply_in

BOT, LEE, CHANNEL = "bot", "lee", "dm"
WIKI = "http://localhost:6875/books/it/page/vpn"
TICKET = "http://localhost:3080/issues/7"


async def test_links_in_markdown_and_bare_text() -> None:
    text = f"See [the VPN page]({WIKI}), and {TICKET}. Also <{WIKI}>; **{TICKET}**"
    assert links_in(text) == [WIKI, TICKET]


def reply(message: str) -> Reply:
    return Reply("post", "root", CHANNEL, BOT, LEE, message)


async def test_unreturned_links_are_flagged() -> None:
    made_up = "http://localhost:6875/books/it/page/made-up"
    found = unreturned(reply(f"[a]({WIKI}) [b]({made_up}) [c]({TICKET})"), [WIKI], [TICKET])
    assert found == [made_up]  # the ticket link was written by a person in the thread


def links(sessions: Sessions) -> ReturnedLinks:
    return ReturnedLinks(sessions, window_minutes=60)


async def test_returned_links_are_per_conversation(sessions: Sessions) -> None:
    store = links(sessions)
    await store.record(tool="search_knowledge", bot_user_id=BOT, user_id=LEE, channel_id=CHANNEL, urls=[WIKI])
    await store.record(
        tool="search_knowledge", bot_user_id=BOT, user_id="ada", channel_id=CHANNEL, urls=[TICKET]
    )
    await store.record(
        tool="search_knowledge", bot_user_id="other", user_id=LEE, channel_id=CHANNEL, urls=[TICKET]
    )
    assert await store.returned_for(reply("")) == [WIKI]


async def test_old_links_fall_out_of_the_window(sessions: Sessions) -> None:
    store = links(sessions)
    await store.record(tool="search_knowledge", bot_user_id=BOT, user_id=LEE, channel_id=CHANNEL, urls=[WIKI])
    async with sessions() as session, session.begin():
        await session.execute(update(ReturnedLink).values(at=ReturnedLink.at - timedelta(hours=2)))
    assert await store.returned_for(reply("")) == []


async def test_each_post_version_is_checked_once(sessions: Sessions) -> None:
    store = links(sessions)
    assert await store.save_check(reply("v1"), 0, [])
    assert not await store.save_check(reply("v1"), 0, [])
    assert await store.save_check(reply("v2"), 0, [])


def event(
    message: str, user_id: str = BOT, props: dict[str, Any] | None = None, name: str = "posted"
) -> dict[str, Any]:
    post = {
        "id": "post",
        "root_id": "root",
        "channel_id": CHANNEL,
        "user_id": user_id,
        "message": message,
        "props": {REQUESTER_PROP: LEE} if props is None else props,
    }
    return {"event": name, "data": {"post": json.dumps(post)}}


async def test_reply_in_skips_what_is_not_an_llm_reply() -> None:
    assert reply_in(BOT, event("hi")) == Reply("post", "root", CHANNEL, BOT, LEE, "hi")
    assert reply_in(BOT, event("hi", name="post_edited")) is not None
    assert reply_in(BOT, event("hi", name="typing")) is None
    assert reply_in(BOT, event("hi", user_id=LEE)) is None  # a person's post
    assert reply_in(BOT, event("")) is None  # the empty post before a tool call
    assert reply_in(BOT, event("hi", props={})) is None  # the scheduler's report: no requester
    assert reply_in(BOT, event("hi", props={REQUESTER_PROP: LEE, FLAG_PROP: True})) is None  # our flag


@dataclass
class FakeReader:
    messages: list[str] = field(default_factory=list)

    async def given_messages(self, root_id: str) -> list[str]:
        return self.messages

    async def username(self, user_id: str) -> str:
        return "lee.kowalski"


@dataclass
class FakePoster:
    posted: list[tuple[Reply, str]] = field(default_factory=list)

    async def post_flag(self, reply: Reply, message: str) -> None:
        self.posted.append((reply, message))


async def test_checker_flags_once_in_the_thread(sessions: Sessions) -> None:
    store = links(sessions)
    await store.record(tool="search_knowledge", bot_user_id=BOT, user_id=LEE, channel_id=CHANNEL, urls=[WIKI])
    poster = FakePoster()
    checker = CitationChecker(store, FakeReader(), poster, {})
    made_up = "http://localhost:6875/books/hr/page/salaries"
    message = f"See [VPN]({WIKI}) and [salaries]({made_up})"
    assert await checker.handle(BOT, event(message)) == [made_up]
    assert await checker.handle(BOT, event(message, name="post_edited")) == [
        made_up
    ]  # same text: no second flag
    [(flagged_reply, text)] = poster.posted
    assert flagged_reply.root_id == "root"
    assert made_up in text
    assert "@lee.kowalski" in text
    async with sessions() as session:
        rows = (await session.execute(select(CitationCheck.links, CitationCheck.flagged))).all()
    assert [tuple(row) for row in rows] == [(2, [made_up])]


async def test_checker_is_quiet_when_every_link_was_returned(sessions: Sessions) -> None:
    store = links(sessions)
    await store.record(tool="get_document", bot_user_id=BOT, user_id=LEE, channel_id=CHANNEL, urls=[WIKI])
    poster = FakePoster()
    assert await CitationChecker(store, FakeReader(), poster, {}).handle(BOT, event(f"see {WIKI}.")) == []
    assert poster.posted == []


async def test_checker_accepts_links_from_the_coworkers_instructions(sessions: Sessions) -> None:
    form = "http://localhost:3080/projects/it"
    poster = FakePoster()
    checker = CitationChecker(links(sessions), FakeReader(), poster, {BOT: [form]})
    assert await checker.handle(BOT, event(f"File a ticket: {form}")) == []
    assert poster.posted == []


class ThreadAdmin(Mattermost):
    """GET /posts/<root>/thread with a person's post, a scheduled report, an earlier LLM
    reply and one of our flags."""

    def __init__(self) -> None:
        pass

    async def api(self, method: str, path: str, body: Any = None) -> Any:
        posts = [
            {"message": "see http://people.example/a", "props": {}},
            {"message": "report http://report.example/b", "props": {"from_bot": "true"}},
            {"message": "reply http://made-up.example/c", "props": {REQUESTER_PROP: LEE}},
            {"message": "flag http://made-up.example/c", "props": {FLAG_PROP: True}},
        ]
        return {"posts": {str(index): post for index, post in enumerate(posts)}}


async def test_people_and_scheduled_reports_give_links_llm_replies_and_flags_dont() -> None:
    messages = await AdminReader(ThreadAdmin()).given_messages("root")
    assert [link for message in messages for link in links_in(message)] == [
        "http://people.example/a",
        "http://report.example/b",
    ]
