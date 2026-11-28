import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import psycopg

from foo_coworkers.security.citations import Reply, ReturnedLinks, links_in, unreturned
from foo_coworkers.security.listener import FLAG_PROP, REQUESTER_PROP, CitationChecker, reply_in

Connect = Callable[[], psycopg.Connection[tuple[object, ...]]]

BOT, LEE, CHANNEL = "bot", "lee", "dm"
WIKI = "http://localhost:6875/books/it/page/vpn"
TICKET = "http://localhost:3080/issues/7"


def test_links_in_markdown_and_bare_text() -> None:
    text = f"See [the VPN page]({WIKI}), and {TICKET}. Also <{WIKI}>; **{TICKET}**"
    assert links_in(text) == [WIKI, TICKET]


def reply(message: str) -> Reply:
    return Reply("post", "root", CHANNEL, BOT, LEE, message)


def test_unreturned_links_are_flagged() -> None:
    made_up = "http://localhost:6875/books/it/page/made-up"
    found = unreturned(reply(f"[a]({WIKI}) [b]({made_up}) [c]({TICKET})"), [WIKI], [TICKET])
    assert found == [made_up]  # the ticket link was written by a person in the thread


def links(connect: Connect) -> ReturnedLinks:
    return ReturnedLinks(connect, window_minutes=60)


def test_returned_links_are_per_conversation(db_connect: Connect) -> None:
    store = links(db_connect)
    store.record(tool="search_knowledge", bot_user_id=BOT, user_id=LEE, channel_id=CHANNEL, urls=[WIKI])
    store.record(tool="search_knowledge", bot_user_id=BOT, user_id="ada", channel_id=CHANNEL, urls=[TICKET])
    store.record(tool="search_knowledge", bot_user_id="other", user_id=LEE, channel_id=CHANNEL, urls=[TICKET])
    assert store.returned_for(reply("")) == [WIKI]


def test_old_links_fall_out_of_the_window(db_connect: Connect) -> None:
    store = links(db_connect)
    store.record(tool="search_knowledge", bot_user_id=BOT, user_id=LEE, channel_id=CHANNEL, urls=[WIKI])
    with db_connect() as conn:
        conn.execute("update security.returned_links set at = now() - interval '2 hours'")
    assert store.returned_for(reply("")) == []


def test_each_post_version_is_checked_once(db_connect: Connect) -> None:
    store = links(db_connect)
    assert store.save_check(reply("v1"), 0, [])
    assert not store.save_check(reply("v1"), 0, [])
    assert store.save_check(reply("v2"), 0, [])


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


def test_reply_in_skips_what_is_not_an_llm_reply() -> None:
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

    def human_messages(self, root_id: str) -> list[str]:
        return self.messages

    def username(self, user_id: str) -> str:
        return "lee.kowalski"


@dataclass
class FakePoster:
    posted: list[tuple[Reply, str]] = field(default_factory=list)

    def post_flag(self, reply: Reply, message: str) -> None:
        self.posted.append((reply, message))


def test_checker_flags_once_in_the_thread(db_connect: Connect) -> None:
    store = links(db_connect)
    store.record(tool="search_knowledge", bot_user_id=BOT, user_id=LEE, channel_id=CHANNEL, urls=[WIKI])
    poster = FakePoster()
    checker = CitationChecker(store, FakeReader(), poster)
    made_up = "http://localhost:6875/books/hr/page/salaries"
    message = f"See [VPN]({WIKI}) and [salaries]({made_up})"
    assert checker.handle(BOT, event(message)) == [made_up]
    assert checker.handle(BOT, event(message, name="post_edited")) == [made_up]  # same text: no second flag
    [(flagged_reply, text)] = poster.posted
    assert flagged_reply.root_id == "root"
    assert made_up in text
    assert "@lee.kowalski" in text
    with db_connect() as conn:
        rows = conn.execute("select links, flagged from security.citation_checks").fetchall()
    assert rows == [(2, [made_up])]


def test_checker_is_quiet_when_every_link_was_returned(db_connect: Connect) -> None:
    store = links(db_connect)
    store.record(tool="get_document", bot_user_id=BOT, user_id=LEE, channel_id=CHANNEL, urls=[WIKI])
    poster = FakePoster()
    assert CitationChecker(store, FakeReader(), poster).handle(BOT, event(f"see {WIKI}.")) == []
    assert poster.posted == []
