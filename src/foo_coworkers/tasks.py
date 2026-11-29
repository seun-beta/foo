"""The Celery tasks (D-64): sync one item, catch up on Mattermost, post due scheduled
reports, crawl.

Each worker process keeps one event loop and one ``Services`` (opened on its first task),
so database connections and admin logins are reused across tasks. Each task gets fresh
connectors, so users, channels and projects are read again.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from celery import Task
from celery.utils.time import get_exponential_backoff_interval

from foo_coworkers import db
from foo_coworkers.celery_app import CATCH_UP_TASK, CRAWL_TASK, SCHEDULER_TASK, SYNC_ITEM_TASK, celery_app
from foo_coworkers.coworkers import scheduler
from foo_coworkers.coworkers.form import all_templates
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.knowledge.connectors import Connectors
from foo_coworkers.knowledge.crawl import crawl as crawl_index
from foo_coworkers.observability import tracing
from foo_coworkers.services import Services
from foo_coworkers.settings import get_settings
from foo_coworkers.sync import mattermost, worker

log = logging.getLogger(__name__)


class WorkerRuntime:
    """One event loop and one ``Services`` per worker process."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.services: Services | None = None

    def run[Result](self, job: Callable[..., Awaitable[Result]], *args: Any) -> Result:
        if self.loop is None:
            self.loop = asyncio.new_event_loop()
        if self.services is None:
            self.services = self.loop.run_until_complete(Services.open(get_settings()))
        return self.loop.run_until_complete(job(self.services, *args))


RUNTIME = WorkerRuntime()


@celery_app.task(name=SYNC_ITEM_TASK, bind=True, max_retries=get_settings().sync.max_attempts)
def sync_item(task: Task, source: str, item_type: str, item_id: str) -> None:
    try:
        RUNTIME.run(worker.sync_item, source, item_type, item_id)
    except Exception as error:
        if not worker.is_temporary(error):
            raise
        sync = get_settings().sync
        wait = get_exponential_backoff_interval(
            sync.retry_base_seconds, task.request.retries, sync.retry_max_seconds, full_jitter=True
        )
        raise task.retry(exc=error, countdown=wait) from error


@celery_app.task(name=CATCH_UP_TASK)
def mm_catch_up() -> int:
    return RUNTIME.run(mattermost.catch_up)


async def post_due_reports(services: Services) -> list[str]:
    settings = services.settings
    admin = await Mattermost.login_admin(settings)
    try:
        async with db.session_scope(services.sessions) as session:
            knowledge = services.knowledge.knowledge(session)
            posted = await scheduler.run_due(
                await all_templates(settings, services.sessions),
                index=knowledge.index,
                access=knowledge.access,
                registry=services.registry(),
                admin=admin,
                poster=scheduler.BotPoster(admin),
            )
    finally:
        await admin.aclose()
    tracing.flush()
    return posted


@celery_app.task(name=SCHEDULER_TASK)
def run_scheduler() -> list[str]:
    return RUNTIME.run(post_due_reports)


async def crawl_all(services: Services, full: bool) -> str:
    connectors = Connectors(services.knowledge.clients)
    report = await crawl_index(
        services.sessions, connectors, services.knowledge.embedder, services.settings, full=full
    )
    return json.dumps(report, default=str)


@celery_app.task(name=CRAWL_TASK)
def crawl(full: bool) -> str:
    return RUNTIME.run(crawl_all, full)
