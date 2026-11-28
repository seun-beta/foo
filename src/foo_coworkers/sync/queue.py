"""Hand work to Celery (D-64) by task name: one ``sync_item`` task per changed item, or a
Mattermost catch-up."""

from __future__ import annotations

import asyncio

from foo_coworkers.celery_app import CATCH_UP_TASK, SYNC_ITEM_TASK, celery_app
from foo_coworkers.sync.webhooks import NewEvent


async def enqueue(events: list[NewEvent]) -> None:
    """Queue a task per distinct item (publishing to Redis blocks, so it runs in a thread)."""
    items = sorted({(event.source, event.item_type, event.item_id) for event in events})
    for item in items:
        await asyncio.to_thread(celery_app.send_task, SYNC_ITEM_TASK, args=item)


async def enqueue_catch_up() -> None:
    await asyncio.to_thread(celery_app.send_task, CATCH_UP_TASK)
