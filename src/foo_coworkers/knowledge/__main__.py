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
import asyncio
import json
import time
from collections.abc import Awaitable, Callable

from sqlalchemy import func, select

from foo_coworkers import db
from foo_coworkers.contracts import CallContext, Scope
from foo_coworkers.knowledge import Knowledge, KnowledgeServices
from foo_coworkers.knowledge.clients import get
from foo_coworkers.knowledge.crawl import crawl
from foo_coworkers.models import Chunk
from foo_coworkers.settings import get_settings


async def run_crawl(services: KnowledgeServices, sessions: db.Sessions, args: argparse.Namespace) -> None:
    started = time.monotonic()
    report = await crawl(sessions, services.connectors, services.embedder, services.settings, full=args.full)
    async with sessions() as session:
        report["chunks"] = await session.scalar(select(func.count()).select_from(Chunk))
    report["seconds"] = round(time.monotonic() - started, 1)
    print(json.dumps(report, indent=2, default=str))


async def dm_as(services: KnowledgeServices, username: str) -> CallContext:
    """A DM context for ``username``, for trying things out from the command line."""
    user = await get(services.clients.mm, f"/users/username/{username}")
    return CallContext(
        user_id=user["id"],
        username=username,
        channel_id="cli",
        channel_type="D",
        team_id="cli",
        bot_user_id="cli",
    )


async def print_search(
    knowledge: Knowledge, ctx: CallContext, args: argparse.Namespace, scope: Scope
) -> None:
    limit = knowledge.index.settings.search_results
    for hit in await knowledge.index.search(args.text, ctx=ctx, scope=scope, limit=limit):
        flags = f" STALE({hit.stale_reason})" if hit.stale else ""
        flags += f" DISPUTED x{len(hit.conflicts_with)}" if hit.conflicts_with else ""
        print(f"{hit.score:.4f} {hit.updated_at:%Y-%m-%d} {hit.title}{flags}\n        {hit.url}")


async def print_conflicts(
    knowledge: Knowledge, ctx: CallContext, args: argparse.Namespace, scope: Scope
) -> None:
    for conflict in await knowledge.index.conflicts(args.text, ctx=ctx, scope=scope):
        print(conflict.summary)
        for hit in conflict.hits:
            print(f"    {hit.updated_at:%Y-%m-%d} {hit.title} {hit.url}")


async def print_who_owns(
    knowledge: Knowledge, ctx: CallContext, args: argparse.Namespace, scope: Scope
) -> None:
    for claim in await knowledge.graph.who_owns(args.text, ctx=ctx):
        stale = " STALE" if claim.stale else ""
        print(f"{claim.confidence:.2f} {claim.who} channel={claim.channel}{stale}")
        for evidence in claim.evidence:
            flag = " (stale)" if evidence.stale else ""
            print(f"    {evidence.kind}{flag}: {evidence.detail} {evidence.url}")


QUERIES: dict[str, Callable[[Knowledge, CallContext, argparse.Namespace, Scope], Awaitable[None]]] = {
    "search": print_search,
    "conflicts": print_conflicts,
    "who-owns": print_who_owns,
}


async def run_query(services: KnowledgeServices, sessions: db.Sessions, args: argparse.Namespace) -> None:
    ctx = await dm_as(services, args.username)
    scope = Scope(sources=services.settings.knowledge.cli_sources)
    async with db.session_scope(sessions) as session:
        await QUERIES[args.command](services.knowledge(session), ctx, args, scope)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m foo_coworkers.knowledge")
    commands = parser.add_subparsers(dest="command", required=True)
    crawl_command = commands.add_parser("crawl")
    kind = crawl_command.add_mutually_exclusive_group(required=True)
    kind.add_argument("--full", action="store_true")
    kind.add_argument("--incremental", action="store_true")
    for name in QUERIES:
        command = commands.add_parser(name)
        command.add_argument("text")
        command.add_argument("--as", dest="username", required=True)
    return parser.parse_args()


async def run(args: argparse.Namespace) -> None:
    settings = get_settings()
    engine = db.engine(settings.db_url)
    services = await KnowledgeServices.open(settings)
    try:
        command = run_crawl if args.command == "crawl" else run_query
        await command(services, db.sessions(engine), args)
    finally:
        await services.aclose()
        await engine.dispose()


def main() -> None:
    asyncio.run(run(parse_args()))


if __name__ == "__main__":
    main()
