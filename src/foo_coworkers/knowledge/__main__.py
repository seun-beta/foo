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

from foo_coworkers.contracts import CallContext, Scope
from foo_coworkers.knowledge import build
from foo_coworkers.knowledge.clients import get
from foo_coworkers.knowledge.crawl import crawl
from foo_coworkers.settings import get_settings

ALL = Scope(sources=frozenset({"bookstack", "redmine", "gitea", "mattermost"}))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m foo_coworkers.knowledge")
    commands = parser.add_subparsers(dest="command", required=True)
    crawl_cmd = commands.add_parser("crawl")
    kind = crawl_cmd.add_mutually_exclusive_group(required=True)
    kind.add_argument("--full", action="store_true")
    kind.add_argument("--incremental", action="store_true")
    for name in ("search", "conflicts", "who-owns"):
        cmd = commands.add_parser(name)
        cmd.add_argument("text")
        cmd.add_argument("--as", dest="username", required=True)
    args = parser.parse_args()

    knowledge = build(get_settings())
    try:
        if args.command == "crawl":
            started = time.monotonic()
            index = knowledge.index
            report = crawl(knowledge.conn, index.connectors, index.embedder, get_settings(), full=args.full)
            report["chunks"] = knowledge.conn.execute("select count(*) from knowledge.chunks").fetchone()
            report["seconds"] = round(time.monotonic() - started, 1)
            print(json.dumps(report, indent=2, default=str))
            return
        user = get(knowledge.clients.mm, f"/users/username/{args.username}")
        ctx = CallContext(
            user_id=user["id"],
            username=args.username,
            channel_id="cli",
            channel_type="D",
            team_id="cli",
            bot_user_id="cli",
        )
        if args.command == "search":
            for hit in knowledge.index.search(args.text, ctx=ctx, scope=ALL):
                flags = f" STALE({hit.stale_reason})" if hit.stale else ""
                flags += f" DISPUTED x{len(hit.conflicts_with)}" if hit.conflicts_with else ""
                print(f"{hit.score:.4f} {hit.updated_at:%Y-%m-%d} {hit.title}{flags}\n        {hit.url}")
        elif args.command == "conflicts":
            for conflict in knowledge.index.conflicts(args.text, ctx=ctx, scope=ALL):
                print(conflict.summary)
                for hit in conflict.hits:
                    print(f"    {hit.updated_at:%Y-%m-%d} {hit.title} {hit.url}")
        else:
            for claim in knowledge.graph.who_owns(args.text, ctx=ctx):
                stale = " STALE" if claim.stale else ""
                print(f"{claim.confidence:.2f} {claim.who} channel={claim.channel}{stale}")
                for e in claim.evidence:
                    print(f"    {e.kind}{' (stale)' if e.stale else ''}: {e.detail} {e.url}")
    finally:
        knowledge.close()


if __name__ == "__main__":
    main()
