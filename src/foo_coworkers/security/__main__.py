"""The security CLI (WS-7). The citation listener runs inside the app (``app.py``).

uv run python -m foo_coworkers.security scan     # screen the index: code + pre-filter + a sample
"""

from __future__ import annotations

import asyncio
import sys

from foo_coworkers import db
from foo_coworkers.security import scan
from foo_coworkers.security.screen import Classifications, Classifier, ContentScreen
from foo_coworkers.settings import get_settings


async def run_scan() -> None:
    settings = get_settings()
    section = settings.security
    engine = db.engine(settings.db_url)
    sessions = db.sessions(engine)
    classifier = Classifier(settings.openai_api_key, section)
    screen = ContentScreen(classifier, Classifications(sessions), section.classifier_workers)
    try:
        async with sessions() as session:
            total, groups = await scan.scan(session, screen, section.scan_sample, section.classifier_workers)
    finally:
        await classifier.aclose()
        await engine.dispose()
    print("\n".join(scan.report(total, groups, section.scan_report_chars)))
    tokens = ", ".join(f"{name}={count}" for name, count in classifier.tokens.items())
    print(f"\nclassifier calls (cache misses): {classifier.calls}; {tokens or 'no tokens'}")


def main() -> None:
    if sys.argv[1:] != ["scan"]:
        sys.exit("usage: python -m foo_coworkers.security scan")
    asyncio.run(run_scan())


if __name__ == "__main__":
    main()
