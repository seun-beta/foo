"""The Celery app (D-64): Redis as the broker, and Celery beat's schedule. The tasks are in
``tasks.py``; code that only queues work sends tasks by name, so it never imports them.

    uv run celery -A foo_coworkers.tasks worker --beat --concurrency 2 --loglevel info
"""

from __future__ import annotations

from celery import Celery

from foo_coworkers.settings import get_settings

SYNC_ITEM_TASK = "foo.sync_item"
CATCH_UP_TASK = "foo.mm_catch_up"
SCHEDULER_TASK = "foo.run_scheduler"
CRAWL_TASK = "foo.crawl"

settings = get_settings()
celery_app = Celery("foo_coworkers", broker=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,  # a task a worker dies on is delivered again
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    worker_send_task_events=True,  # Flower (D-69) sees each task's state from these events
    task_send_sent_event=True,
    beat_schedule={
        "mattermost-catch-up": {"task": CATCH_UP_TASK, "schedule": settings.sync.mm_catchup_seconds},
        "scheduled-reports": {"task": SCHEDULER_TASK, "schedule": settings.coworkers.poll_seconds},
        "crawl-incremental": {
            "task": CRAWL_TASK,
            "schedule": settings.sync.crawl_incremental_hours * 3600,
            "kwargs": {"full": False},
        },
        "crawl-full": {
            "task": CRAWL_TASK,
            "schedule": settings.sync.crawl_full_days * 86400,
            "kwargs": {"full": True},
        },
    },
)
