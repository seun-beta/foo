"""The security CLI (WS-7).

uv run python -m foo_coworkers.security listen   # the citation listener (D-60), runs until Ctrl-C
uv run python -m foo_coworkers.security scan     # screen the index: code + pre-filter + a sample
"""

from __future__ import annotations

import argparse
import logging

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.db import connect, fetch_values
from foo_coworkers.security import listener, scan
from foo_coworkers.security.citations import ReturnedLinks
from foo_coworkers.security.screen import Classifications, Classifier, ContentScreen
from foo_coworkers.settings import Settings, get_settings


def listen(settings: Settings) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    with connect() as conn:
        bots = [str(bot) for bot in fetch_values(conn, "select bot_user_id from coworkers.coworkers")]
    socket_url = settings.mm_url.replace("http", "ws", 1) + "/api/v4/websocket"
    links = ReturnedLinks(connect, settings.security.citation_window_minutes)
    listener.run(Mattermost.login_admin(), bots, links, socket_url, settings.security.listener_retry_seconds)


def run_scan(settings: Settings) -> None:
    section = settings.security
    classifier = Classifier(settings.openai_api_key, section)
    screen = ContentScreen(classifier, Classifications(connect), section.classifier_workers)
    with connect() as conn:
        total, groups = scan.scan(conn, screen, section.scan_sample, section.classifier_workers)
    print("\n".join(scan.report(total, groups, section.scan_report_chars)))
    tokens = ", ".join(f"{name}={count}" for name, count in classifier.tokens.items())
    print(f"\nclassifier calls (cache misses): {classifier.calls}; {tokens or 'no tokens'}")


COMMANDS = {"listen": listen, "scan": run_scan}


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m foo_coworkers.security")
    parser.add_argument("command", choices=sorted(COMMANDS))
    COMMANDS[parser.parse_args().command](get_settings())


if __name__ == "__main__":
    main()
