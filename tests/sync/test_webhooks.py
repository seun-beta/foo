import json

from foo_coworkers.sync.mattermost import events_of
from foo_coworkers.sync.webhooks import HOOKS, NewEvent, hmac_hex

SECRET = "s3cret"


def test_gitea_signature_and_events() -> None:
    body = json.dumps({"repository": {"full_name": "foo/billing"}}).encode()
    hook = HOOKS["gitea"]
    assert hook.verified({"X-Gitea-Signature": hmac_hex(SECRET, body)}, {}, body, SECRET)
    assert not hook.verified({"X-Gitea-Signature": hmac_hex("other", body)}, {}, body, SECRET)
    assert hook.events({"X-Gitea-Event": "push"}, json.loads(body)) == [
        NewEvent("gitea", "repo", "foo/billing", "push")
    ]
    comment_on_issue = {"action": "created", "issue": {"number": 3, "pull_request": None}, "repository": {}}
    assert hook.events({"X-Gitea-Event": "issue_comment"}, comment_on_issue) == []
    comment_on_pull = {
        "action": "created",
        "issue": {"number": 3, "pull_request": {"merged": False}},
        "repository": {"full_name": "foo/billing"},
    }
    assert hook.events({"X-Gitea-Event": "issue_comment"}, comment_on_pull) == [
        NewEvent("gitea", "pull", "foo/billing:3", "comment created")
    ]
    assert hook.events({"X-Gitea-Event": "release"}, {}) == []


def test_redmine_signature_and_events() -> None:
    payload = {"type": "issue.updated", "data": {"issue": {"id": 653}, "journal": {}}}
    body = json.dumps(payload).encode()
    hook = HOOKS["redmine"]
    assert hook.verified({"X-Redmine-Signature-256": "sha256=" + hmac_hex(SECRET, body)}, {}, body, SECRET)
    assert not hook.verified({"X-Redmine-Signature-256": hmac_hex(SECRET, body)}, {}, body, SECRET)
    assert hook.events({}, payload) == [NewEvent("redmine", "issue", "653", "issue.updated")]
    assert hook.events({}, {"type": "news.created", "data": {}}) == []


def test_bookstack_secret_and_events() -> None:
    hook = HOOKS["bookstack"]
    assert hook.verified({}, {"token": SECRET}, b"{}", SECRET)
    assert not hook.verified({}, {}, b"{}", SECRET)
    page = {
        "event": "permissions_update",
        "url": "http://localhost:6875/books/ws-6-sync-test/page/probe",
        "related_item": {"id": 58, "type": "page", "book_id": 57},
    }
    assert hook.events({}, page) == [NewEvent("bookstack", "page", "58", "permissions_update")]
    chapter = {
        "event": "chapter_delete",
        "url": "http://localhost:6875/books/runbooks-book/chapter/old",
        "related_item": {"id": 4, "type": "chapter", "book_id": 2},
    }
    assert hook.events({}, chapter) == [NewEvent("bookstack", "book", "runbooks-book", "chapter_delete")]
    role = {"event": "role_update", "url": "", "related_item": {"id": 5}}
    assert hook.events({}, role) == [NewEvent("bookstack", "identity", "bookstack", "role_update")]
    assert hook.events({}, {"event": "auth_login", "related_item": {}}) == []


def test_mattermost_websocket_events() -> None:
    reply = {"id": "p2", "root_id": "p1"}
    posted = {"event": "posted", "data": {"post": json.dumps(reply), "channel_type": "O"}, "broadcast": {}}
    assert events_of(posted) == [NewEvent("mattermost", "thread", "p1", "posted")]
    direct = {"event": "posted", "data": {"post": json.dumps(reply), "channel_type": "D"}, "broadcast": {}}
    assert events_of(direct) == []
    removed = {"event": "user_removed", "data": {"channel_id": "c1"}, "broadcast": {"channel_id": ""}}
    assert events_of(removed) == [NewEvent("mattermost", "channel", "c1", "user_removed")]
    assert events_of({"event": "typing", "data": {}, "broadcast": {}}) == []
