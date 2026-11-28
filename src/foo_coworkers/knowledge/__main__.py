"""Command line for the knowledge layer.

    python -m foo_coworkers.knowledge crawl --full | --incremental
    python -m foo_coworkers.knowledge search "where is customer data stored?" --as lee.kowalski
    python -m foo_coworkers.knowledge conflicts "runbook identity" --as lee.kowalski
    python -m foo_coworkers.knowledge who-owns billing --as ada.ali

``search``, ``conflicts`` and ``who-owns`` run as that person in a DM (whole scope),
for trying things out; the MCP servers build the real context per call.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable

from foo_coworkers.contracts import CallContext, Scope
from foo_coworkers.db import fetch_value
from foo_coworkers.knowledge import Knowledge, build
from foo_coworkers.knowledge.clients import get
from foo_coworkers.knowledge.crawl import crawl
from foo_coworkers.settings import Settings, get_settings


def run_crawl(knowledge: Knowledge, args: argparse.Namespace, settings: Settings) -> None:
    started = time.monotonic()
    index = knowledge.index
    report = crawl(knowledge.conn, index.connectors, index.embedder, settings, full=args.full)
    report["chunks"] = fetch_value(knowledge.conn, "select count(*) from knowledge.chunks")
    report["seconds"] = round(time.monotonic() - started, 1)
    print(json.dumps(report, indent=2, default=str))


def dm_as(knowledge: Knowledge, username: str) -> CallContext:
    """A DM context for ``username``, for trying things out from the command line."""
    user = get(knowledge.clients.mm, f"/users/username/{username}")
    return CallContext(
        user_id=user["id"],
        username=username,
        channel_id="cli",
        channel_type="D",
        team_id="cli",
        bot_user_id="cli",
    )


def run_search(knowledge: Knowledge, args: argparse.Namespace, settings: Settings) -> None:
    ctx = dm_as(knowledge, args.username)
    scope = Scope(sources=settings.knowledge.cli_sources)
    for hit in knowledge.index.search(
        args.text, ctx=ctx, scope=scope, limit=settings.knowledge.search_results
    ):
        flags = f" STALE({hit.stale_reason})" if hit.stale else ""
        flags += f" DISPUTED x{len(hit.conflicts_with)}" if hit.conflicts_with else ""
        print(f"{hit.score:.4f} {hit.updated_at:%Y-%m-%d} {hit.title}{flags}\n        {hit.url}")


def run_conflicts(knowledge: Knowledge, args: argparse.Namespace, settings: Settings) -> None:
    ctx = dm_as(knowledge, args.username)
    scope = Scope(sources=settings.knowledge.cli_sources)
    for conflict in knowledge.index.conflicts(args.text, ctx=ctx, scope=scope):
        print(conflict.summary)
        for hit in conflict.hits:
            print(f"    {hit.updated_at:%Y-%m-%d} {hit.title} {hit.url}")


def run_who_owns(knowledge: Knowledge, args: argparse.Namespace, settings: Settings) -> None:
    for claim in knowledge.graph.who_owns(args.text, ctx=dm_as(knowledge, args.username)):
        stale = " STALE" if claim.stale else ""
        print(f"{claim.confidence:.2f} {claim.who} channel={claim.channel}{stale}")
        for evidence in claim.evidence:
            flag = " (stale)" if evidence.stale else ""
            print(f"    {evidence.kind}{flag}: {evidence.detail} {evidence.url}")


COMMANDS: dict[str, Callable[[Knowledge, argparse.Namespace, Settings], None]] = {
    "crawl": run_crawl,
    "search": run_search,
    "conflicts": run_conflicts,
    "who-owns": run_who_owns,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m foo_coworkers.knowledge")
    commands = parser.add_subparsers(dest="command", required=True)
    crawl_command = commands.add_parser("crawl")
    kind = crawl_command.add_mutually_exclusive_group(required=True)
    kind.add_argument("--full", action="store_true")
    kind.add_argument("--incremental", action="store_true")
    for name in ("search", "conflicts", "who-owns"):
        command = commands.add_parser(name)
        command.add_argument("text")
        command.add_argument("--as", dest="username", required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = get_settings()
    knowledge = build(settings)
    try:
        COMMANDS[args.command](knowledge, args, settings)
    finally:
        knowledge.close()


if __name__ == "__main__":
    main()
