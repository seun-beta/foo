"""The coworker registry in foo-db (schema ``coworkers``). Implements
``contracts.CoworkerRegistry``: the MCP servers look up a coworker's scope by the bot
user id the plugin sends in ``_meta``. Each method uses its own short session."""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import InstrumentedAttribute

from foo_coworkers.contracts import CoworkerConfig
from foo_coworkers.coworkers.templates import scope_from_dict, scope_to_dict
from foo_coworkers.db import Sessions
from foo_coworkers.models import Coworker


class DbCoworkerRegistry:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def by_bot_user_id(self, bot_user_id: str) -> CoworkerConfig:
        return await self._one(Coworker.bot_user_id, bot_user_id)

    async def by_name(self, name: str) -> CoworkerConfig:
        return await self._one(Coworker.name, name)

    async def all(self) -> list[CoworkerConfig]:
        async with self._sessions() as session:
            rows = await session.scalars(select(Coworker).order_by(Coworker.name))
            return [_config(row) for row in rows]

    async def set_paused_by(self, name: str, username: str | None) -> None:
        """Pause as ``username``, or resume with None. Raises KeyError for an unknown coworker."""
        async with self._sessions() as session, session.begin():
            found = await session.scalar(
                update(Coworker)
                .where(Coworker.name == name)
                .values(paused_by=username)
                .returning(Coworker.name)
            )
        if found is None:
            raise KeyError(name)

    async def paused_by(self, name: str) -> str | None:
        """None for a running coworker or one not provisioned yet."""
        async with self._sessions() as session:
            return await session.scalar(select(Coworker.paused_by).where(Coworker.name == name))

    async def bot_user_ids(self) -> list[str]:
        async with self._sessions() as session:
            return list(await session.scalars(select(Coworker.bot_user_id).order_by(Coworker.name)))

    async def _one(self, column: InstrumentedAttribute[str], value: str) -> CoworkerConfig:
        async with self._sessions() as session:
            row = await session.scalar(select(Coworker).where(column == value))
        if row is None:
            raise KeyError(f"no coworker with {column.key} {value!r}")
        return _config(row)

    async def upsert(self, config: CoworkerConfig, *, agent_id: str) -> None:
        values = {
            "name": config.name,
            "agent_id": agent_id,
            "bot_user_id": config.bot_user_id,
            "owner": config.owner,
            "scope": scope_to_dict(config.scope),
            "display_name": config.display_name,
            "routing": config.routing,
            "where": config.where,
        }
        upsert = insert(Coworker).values(values)
        upsert = upsert.on_conflict_do_update(
            index_elements=[Coworker.name], set_={**values, "updated_at": func.now()}
        )
        async with self._sessions() as session, session.begin():
            await session.execute(upsert)


def _config(row: Coworker) -> CoworkerConfig:
    return CoworkerConfig(
        name=row.name,
        bot_user_id=row.bot_user_id,
        owner=row.owner,
        scope=scope_from_dict(row.scope),
        display_name=row.display_name,
        routing=row.routing,
        where=row.where,
        paused_by=row.paused_by,
    )
