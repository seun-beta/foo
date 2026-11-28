"""The coworker registry in foo-db (schema ``coworkers``). Implements
``contracts.CoworkerRegistry``: the MCP servers look up a coworker's scope by the bot
user id the plugin sends in ``_meta`` (D-04). Each method uses its own short session."""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import InstrumentedAttribute

from foo_coworkers.contracts import CoworkerConfig
from foo_coworkers.coworkers.templates import scope_from_dict, scope_to_dict
from foo_coworkers.db import Sessions
from foo_coworkers.models import Coworker, ScheduledRun


class DbCoworkerRegistry:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def by_bot_user_id(self, bot_user_id: str) -> CoworkerConfig:
        return await self._one(Coworker.bot_user_id, bot_user_id)

    async def by_name(self, name: str) -> CoworkerConfig:
        return await self._one(Coworker.name, name)

    async def bot_user_ids(self) -> list[str]:
        async with self._sessions() as session:
            return list(await session.scalars(select(Coworker.bot_user_id).order_by(Coworker.name)))

    async def _one(self, column: InstrumentedAttribute[str], value: str) -> CoworkerConfig:
        async with self._sessions() as session:
            row = await session.scalar(select(Coworker).where(column == value))
        if row is None:
            raise KeyError(f"no coworker with {column.key} {value!r}")
        return CoworkerConfig(
            name=row.name, bot_user_id=row.bot_user_id, owner=row.owner, scope=scope_from_dict(row.scope)
        )

    async def upsert(self, config: CoworkerConfig, *, agent_id: str) -> None:
        values = {
            "name": config.name,
            "agent_id": agent_id,
            "bot_user_id": config.bot_user_id,
            "owner": config.owner,
            "scope": scope_to_dict(config.scope),
        }
        upsert = insert(Coworker).values(values)
        upsert = upsert.on_conflict_do_update(
            index_elements=[Coworker.name], set_={**values, "updated_at": func.now()}
        )
        async with self._sessions() as session, session.begin():
            await session.execute(upsert)

    async def claim_run(self, coworker: str, run_key: str, channel_id: str) -> bool:
        """True if this period's report still has to be posted (no row yet, or an
        earlier attempt failed before posting). The caller then posts and calls
        ``finish_run``."""
        claim = insert(ScheduledRun).values(coworker=coworker, run_key=run_key, channel_id=channel_id)
        async with self._sessions() as session, session.begin():
            await session.execute(claim.on_conflict_do_nothing())
            run = await session.get(ScheduledRun, (coworker, run_key))
        return run is not None and run.post_id is None

    async def finish_run(self, coworker: str, run_key: str, post_id: str) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                update(ScheduledRun)
                .where(ScheduledRun.coworker == coworker, ScheduledRun.run_key == run_key)
                .values(post_id=post_id)
            )
