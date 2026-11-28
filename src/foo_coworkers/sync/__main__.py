"""Event-driven sync (D-08, D-09).

uv run python -m foo_coworkers.sync serve           # webhook receiver, :8800
uv run python -m foo_coworkers.sync worker [--once] # applies pending events to the index
uv run python -m foo_coworkers.sync listen          # Mattermost websocket listener
uv run python -m foo_coworkers.sync replay          # failed events back to pending
"""

from __future__ import annotations

import argparse
import logging

from foo_coworkers.knowledge import connect
from foo_coworkers.knowledge.clients import Clients
from foo_coworkers.knowledge.embed import Embedder
from foo_coworkers.settings import Settings, get_settings
from foo_coworkers.sync import events, mattermost, receiver, worker


def serve(settings: Settings, args: argparse.Namespace) -> None:
    receiver.serve(settings)


def run_worker(settings: Settings, args: argparse.Namespace) -> None:
    with connect(settings) as claim_conn, connect(settings) as conn:
        clients = Clients(settings)
        try:
            worker.run(claim_conn, conn, clients, Embedder(settings.knowledge), settings, once=args.once)
        finally:
            clients.close()


def listen(settings: Settings, args: argparse.Namespace) -> None:
    with connect(settings) as conn:
        mattermost.listen(conn, settings)


def replay(settings: Settings, args: argparse.Namespace) -> None:
    with connect(settings) as conn:
        print(f"{events.replay(conn)} failed event(s) back to pending")


COMMANDS = {"serve": serve, "worker": run_worker, "listen": listen, "replay": replay}


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m foo_coworkers.sync")
    parser.add_argument("command", choices=list(COMMANDS))
    parser.add_argument("--once", action="store_true", help="worker: one batch, then exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per API call otherwise
    COMMANDS[args.command](get_settings(), args)


if __name__ == "__main__":
    main()
