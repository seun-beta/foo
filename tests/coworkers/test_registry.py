import pytest

from foo_coworkers.contracts import CoworkerConfig, Scope
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import Sessions

SCOPE = Scope(sources=frozenset({"bookstack", "redmine"}), projects=frozenset({"it"}))


def config(name: str = "it-helpdesk", owner: str = "luca.petrov", scope: Scope = SCOPE) -> CoworkerConfig:
    return CoworkerConfig(name, "bot1", owner, scope, "IT Helpdesk", "IT questions.", "~help-it")


async def test_lookup_by_bot_and_name(sessions: Sessions) -> None:
    registry = DbCoworkerRegistry(sessions)
    await registry.upsert(config(), agent_id="a1")
    assert await registry.by_bot_user_id("bot1") == config()
    assert (await registry.by_name("it-helpdesk")).bot_user_id == "bot1"
    assert await registry.all() == [config()]


async def test_upsert_replaces_owner_and_scope(sessions: Sessions) -> None:
    registry = DbCoworkerRegistry(sessions)
    await registry.upsert(config("x", "a"), agent_id="a1")
    narrower = Scope(sources=frozenset({"bookstack"}))
    await registry.upsert(config("x", "b", narrower), agent_id="a1")
    assert await registry.by_name("x") == config("x", "b", narrower)


async def test_pause_survives_provisioning_again(sessions: Sessions) -> None:
    registry = DbCoworkerRegistry(sessions)
    await registry.upsert(config(), agent_id="a1")
    await registry.set_paused_by("it-helpdesk", "admin")
    await registry.upsert(config(), agent_id="a1")
    assert (await registry.by_name("it-helpdesk")).paused_by == "admin"
    await registry.set_paused_by("it-helpdesk", None)
    assert (await registry.by_name("it-helpdesk")).paused_by is None
    with pytest.raises(KeyError):
        await registry.set_paused_by("nobody", "admin")
