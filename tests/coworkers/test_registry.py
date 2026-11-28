import psycopg
import pytest

from foo_coworkers.contracts import CoworkerConfig, Scope
from foo_coworkers.coworkers.registry import DbCoworkerRegistry

Conn = psycopg.Connection[tuple[object, ...]]
SCOPE = Scope(sources=frozenset({"bookstack", "redmine"}), projects=frozenset({"it"}))


def test_lookup_by_bot_and_name(db: Conn) -> None:
    registry = DbCoworkerRegistry(db)
    registry.upsert(CoworkerConfig("it-helpdesk", "bot1", "luca.petrov", SCOPE), agent_id="a1")
    assert registry.by_bot_user_id("bot1") == CoworkerConfig("it-helpdesk", "bot1", "luca.petrov", SCOPE)
    assert registry.by_name("it-helpdesk").bot_user_id == "bot1"


def test_unknown_bot_raises_key_error(db: Conn) -> None:
    with pytest.raises(KeyError):
        DbCoworkerRegistry(db).by_bot_user_id("nobody")


def test_upsert_replaces_owner_and_scope(db: Conn) -> None:
    registry = DbCoworkerRegistry(db)
    registry.upsert(CoworkerConfig("x", "bot1", "a", SCOPE), agent_id="a1")
    narrower = Scope(sources=frozenset({"bookstack"}))
    registry.upsert(CoworkerConfig("x", "bot1", "b", narrower), agent_id="a1")
    assert registry.by_name("x") == CoworkerConfig("x", "bot1", "b", narrower)


def test_a_run_is_claimed_until_it_has_a_post(db: Conn) -> None:
    registry = DbCoworkerRegistry(db)
    registry.upsert(CoworkerConfig("x", "bot1", "a", SCOPE), agent_id="a1")
    assert registry.claim_run("x", "168h:1", "c1")
    assert registry.claim_run("x", "168h:1", "c1")  # earlier attempt never posted: retry
    registry.finish_run("x", "168h:1", "p1")
    assert not registry.claim_run("x", "168h:1", "c1")
    assert registry.claim_run("x", "168h:2", "c1")
