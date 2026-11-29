"""Everything a process opens once and shares (D-64): settings, the database engine and
sessions, the admin clients, the embedding model, the Mattermost directory and the
content classifier. The app opens one in its lifespan; each Celery worker process opens
one on its first task. Per-call objects (the guard, the knowledge index over a session)
are built from it by the dependency functions in ``mcp/deps.py``."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from foo_coworkers import db, security
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.knowledge import KnowledgeServices
from foo_coworkers.mcp.guard import SecurityChecks
from foo_coworkers.mcp.mattermost import MattermostDirectory
from foo_coworkers.security.screen import Classifier
from foo_coworkers.settings import Settings


@dataclass(frozen=True)
class Services:
    settings: Settings
    engine: AsyncEngine
    sessions: db.Sessions
    knowledge: KnowledgeServices
    directory: MattermostDirectory
    classifier: Classifier

    @classmethod
    async def open(cls, settings: Settings) -> Services:
        """Refuses to start if a secrets file is readable by group or others."""
        security.check_secret_files(settings.security.secret_files)
        engine = db.engine(settings.db_url)
        directory = await MattermostDirectory.open(
            settings.mm_api_url,
            settings.mm_admin_user,
            settings.mm_admin_password,
            settings.mcp.directory_timeout,
        )
        return cls(
            settings=settings,
            engine=engine,
            sessions=db.sessions(engine),
            knowledge=await KnowledgeServices.open(settings),
            directory=directory,
            classifier=Classifier(settings.openai_api_key, settings.security),
        )

    def registry(self) -> DbCoworkerRegistry:
        return DbCoworkerRegistry(self.sessions)

    def security_checks(self) -> SecurityChecks:
        return security.checks(self.settings.security, self.sessions, self.classifier)

    async def aclose(self) -> None:
        await self.knowledge.aclose()
        await self.directory.aclose()
        await self.classifier.aclose()
        await self.engine.dispose()
