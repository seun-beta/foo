"""``python -m foo_coworkers.coworkers scheduler --once``: post the due scheduled reports now
(Celery beat also runs this every minute)."""

from __future__ import annotations

import asyncio
import sys

from foo_coworkers.services import Services
from foo_coworkers.settings import get_settings
from foo_coworkers.tasks import post_due_reports


async def scheduler_once() -> None:
    services = await Services.open(get_settings())
    try:
        posted = await post_due_reports(services)
    finally:
        await services.aclose()
    print("posted", posted or "nothing (this period's reports already exist)")


def main() -> None:
    if sys.argv[1:] != ["scheduler", "--once"]:
        sys.exit(__doc__)
    asyncio.run(scheduler_once())


if __name__ == "__main__":
    main()
