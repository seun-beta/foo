import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.db import Sessions
from foo_coworkers.models import CitationCheck
from foo_coworkers.security.citations import CheckLog, Reply, links_in, untrusted
from foo_coworkers.security.listener import FLAG_PROP, REQUESTER_PROP, AdminReader, CitationChecker, reply_in

BOT, LEE, CHANNEL = "bot", "lee", "dm"
WIKI = "http://localhost:6875/books/it/page/vpn"
TICKET = "http://localhost:3080/issues/7"


async def test_links_in_markdown_and_bare_text() -> None:
    text = f"See [the VPN page]({WIKI}), and {TICKET}. Also <{WIKI}>; **{TICKET}**"
    assert links_in(text) == [WIKI, TICKET]


def reply(message: str) -> Reply:
    return Reply("post", "root", CHANNEL, BOT, LEE, message)


TRUSTED = frozenset({"localhost:6875", "localhost:3080", "docs.mattermost.com"})


async def test_links_off_trusted_hosts_are_flagged_unless_given() -> None:
    phishing = "https://login.example/foo-sso"
    given = "https://vendor.example/status"
    message = f"[a]({WIKI}) [b](https://docs.mattermost.com) [c]({phishing}) [d]({given}) [e]({TICKET})"
    assert untrusted(reply(message), TRUSTED, [given]) == [phishing]


async def test_a_made_up_path_on_our_hosts_is_not_flagged() -> None:
    assert untrusted(reply("http://LOCALHOST:6875/books/it/page/made-up"), TRUSTED, []) == []


async def test_each_post_version_is_checked_once(sessions: Sessions) -> None:
    checks = CheckLog(sessions)
    assert await checks.save(reply("v1"), 0, [])
    assert not await checks.save(reply("v1"), 0, [])
    assert await checks.save(reply("v2"), 0, [])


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
    assert reply_in(BOT, event("hi", props={})) is None  # a bot post with no requester
    assert reply_in(BOT, event("hi", props={REQUESTER_PROP: LEE, FLAG_PROP: True})) is None  # our flag


@dataclass
class FakeReader:
    messages: list[str] = field(default_factory=list)

    async def given_messages(self, root_id: str) -> list[str]:
        return self.messages


@dataclass
class FakePoster:
    posted: list[tuple[Reply, str]] = field(default_factory=list)

    async def post_flag(self, reply: Reply, message: str) -> None:
        self.posted.append((reply, message))


async def test_checker_flags_once_in_the_thread(sessions: Sessions) -> None:
    poster = FakePoster()
    checker = CitationChecker(CheckLog(sessions), FakeReader(), poster, TRUSTED, {})
    phishing = "https://login.example/foo-sso"
    message = f"See [VPN]({WIKI}) and [sign in]({phishing})"
    assert await checker.handle(BOT, event(message)) == [phishing]
    assert await checker.handle(BOT, event(message, name="post_edited")) == [
        phishing
    ]  # same text: no second flag
    [(flagged_reply, text)] = poster.posted
    assert flagged_reply.root_id == "root"
    assert phishing in text
    async with sessions() as session:
        rows = (await session.execute(select(CitationCheck.links, CitationCheck.flagged))).all()
    assert [tuple(row) for row in rows] == [(2, [phishing])]


async def test_checker_is_quiet_when_every_link_is_ours(sessions: Sessions) -> None:
    poster = FakePoster()
    checker = CitationChecker(CheckLog(sessions), FakeReader(), poster, TRUSTED, {})
    assert await checker.handle(BOT, event(f"see {WIKI} and https://docs.mattermost.com.")) == []
    assert poster.posted == []


async def test_checker_accepts_links_from_people_and_the_coworkers_instructions(sessions: Sessions) -> None:
    form = "https://forms.example/it"
    status = "https://status.example"
    poster = FakePoster()
    checker = CitationChecker(
        CheckLog(sessions), FakeReader([f"is {status} down?"]), poster, TRUSTED, {BOT: [form]}
    )
    assert await checker.handle(BOT, event(f"File a ticket: {form}; status: {status}")) == []
    assert poster.posted == []


class ThreadAdmin(Mattermost):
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


async def test_people_and_bot_posts_give_links_llm_replies_and_flags_dont() -> None:
    messages = await AdminReader(ThreadAdmin()).given_messages("root")
    assert [link for message in messages for link in links_in(message)] == [
        "http://people.example/a",
        "http://report.example/b",
    ]
