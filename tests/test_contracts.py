from typing import Any

import pytest

from foo_coworkers.contracts import CallContext, ContextError, Scope

SECRET = "s3cret"
HEADERS = {"X-Foo-Mcp-Key": SECRET, "X-Mattermost-UserID": "u1"}
META: dict[str, Any] = {
    "com.mattermost/channel_id": "c1",
    "com.mattermost/channel_type": "O",
    "com.mattermost/team_id": "t1",
    "com.mattermost/bot_user_id": "b1",
    "com.mattermost/requesting_user_id": "u1",
}


def build(headers: dict[str, str] = HEADERS, meta: dict[str, Any] | None = META) -> CallContext:
    return CallContext.from_request(headers, meta, secret=SECRET, lookup_username=lambda _id: "lee.kowalski")


def test_from_request_reads_everything() -> None:
    ctx = build()
    assert ctx == CallContext("u1", "lee.kowalski", "c1", "O", "t1", "b1")
    assert not ctx.is_scheduled


def test_headers_are_case_insensitive() -> None:
    assert build({"x-foo-mcp-key": SECRET, "x-mattermost-userid": "u1"}).user_id == "u1"


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Mattermost-UserID": "u1"},
        {"X-Foo-Mcp-Key": "wrong", "X-Mattermost-UserID": "u1"},
        {"X-Foo-Mcp-Key": SECRET},
    ],
)
def test_refuses_bad_headers(headers: dict[str, str]) -> None:
    with pytest.raises(ContextError):
        build(headers)


def test_refuses_empty_secret_config() -> None:
    with pytest.raises(ContextError):
        CallContext.from_request({"X-Mattermost-UserID": "u1"}, META, secret="", lookup_username=str)


def test_refuses_missing_meta() -> None:
    with pytest.raises(ContextError):
        build(meta=None)


@pytest.mark.parametrize("key", list(META))
def test_refuses_each_missing_meta_key(key: str) -> None:
    meta = {name: value for name, value in META.items() if name != key}
    with pytest.raises(ContextError):
        build(meta=meta)


@pytest.mark.parametrize("channel_type", ["D", "G"])
def test_dms_have_no_team(channel_type: str) -> None:
    meta = {name: value for name, value in META.items() if name != "com.mattermost/team_id"}
    ctx = build(meta={**meta, "com.mattermost/channel_type": channel_type})
    assert ctx.team_id == "" and ctx.channel_type == channel_type


def test_channels_need_a_team() -> None:
    meta = {name: value for name, value in META.items() if name != "com.mattermost/team_id"}
    with pytest.raises(ContextError):
        build(meta={**meta, "com.mattermost/channel_type": "P"})


def test_refuses_requester_mismatch() -> None:
    with pytest.raises(ContextError):
        build(meta={**META, "com.mattermost/requesting_user_id": "someone-else"})


def test_refuses_unknown_channel_type() -> None:
    with pytest.raises(ContextError):
        build(meta={**META, "com.mattermost/channel_type": "X"})


def test_scheduled_context() -> None:
    ctx = CallContext.scheduled(
        bot_user_id="b1", bot_username="flagger", channel_id="c1", channel_type="O", team_id="t1"
    )
    assert ctx.is_scheduled and ctx.username == "flagger"


def test_scope() -> None:
    scope = Scope(sources=frozenset({"bookstack", "redmine"}), projects=frozenset({"it"}))
    assert scope.allows("bookstack", "any-book")
    assert scope.allows("redmine", "it")
    assert not scope.allows("redmine", "security")
    assert not scope.allows("gitea", "foo/checkout")
