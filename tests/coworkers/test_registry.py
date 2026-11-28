import pytest

from foo_coworkers.contracts import CoworkerConfig, Scope
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import Sessions

SCOPE = Scope(sources=frozenset({"bookstack", "redmine"}), projects=frozenset({"it"}))


async def test_lookup_by_bot_and_name(sessions: Sessions) -> None:
    registry = DbCoworkerRegistry(sessions)
    await registry.upsert(CoworkerConfig("it-helpdesk", "bot1", "luca.petrov", SCOPE), agent_id="a1")
    assert await registry.by_bot_user_id("bot1") == CoworkerConfig(
        "it-helpdesk", "bot1", "luca.petrov", SCOPE
    )
    assert (await registry.by_name("it-helpdesk")).bot_user_id == "bot1"


async def test_unknown_bot_raises_key_error(sessions: Sessions) -> None:
    with pytest.raises(KeyError):
        await DbCoworkerRegistry(sessions).by_bot_user_id("nobody")


async def test_upsert_replaces_owner_and_scope(sessions: Sessions) -> None:
    registry = DbCoworkerRegistry(sessions)
    await registry.upsert(CoworkerConfig("x", "bot1", "a", SCOPE), agent_id="a1")
    narrower = Scope(sources=frozenset({"bookstack"}))
    await registry.upsert(CoworkerConfig("x", "bot1", "b", narrower), agent_id="a1")
    assert await registry.by_name("x") == CoworkerConfig("x", "bot1", "b", narrower)


async def test_a_run_is_claimed_until_it_has_a_post(sessions: Sessions) -> None:
    registry = DbCoworkerRegistry(sessions)
    await registry.upsert(CoworkerConfig("x", "bot1", "a", SCOPE), agent_id="a1")
    assert await registry.claim_run("x", "168h:1", "c1")
    assert await registry.claim_run("x", "168h:1", "c1")  # earlier attempt never posted: retry
    await registry.finish_run("x", "168h:1", "p1")
    assert not await registry.claim_run("x", "168h:1", "c1")
    assert await registry.claim_run("x", "168h:2", "c1")
