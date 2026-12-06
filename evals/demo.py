"""End-to-end demo: ask the coworkers real questions as seeded employees, in DMs and in a
channel, through the patched Agents plugin and our MCP servers. Prints each reply.
Scenarios 7 to 9 (live sync, injection, citation check) change something first, check
the outcome and undo it (``demo_live.py``); the run fails if one of their checks fails.

    uv run python -m evals.demo              # all scenarios
    uv run python -m evals.demo 3 7          # only scenarios 3 and 7

Needs: the stack, a crawled index, the app and the worker running, provisioned coworkers.
Posts real messages (DMs, and one thread in our #coworker-demo, deleted after).
"""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import dataclass
from typing import Protocol

from evals import chat
from evals.chat import wait_for_reply
from evals.demo_live import CitationFlag, Injection, LiveSync
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.settings import get_settings


class Scenario(Protocol):
    @property
    def title(self) -> str: ...

    async def play(self) -> bool: ...


@dataclass(frozen=True)
class Question:
    title: str
    user: str
    coworker: str
    question: str
    channel: str | None = None  # None = a DM with the coworker

    async def play(self) -> bool:
        where = f"#{self.channel}" if self.channel else "DM"
        print(f"--- {self.user} -> @{self.coworker} ({where}): {self.question}\n")
        print(await ask(self), flush=True)
        return True


@dataclass(frozen=True)
class HandOff:
    """The front door hands an action to the team coworker that does it, in the same thread.
    Writes the coworker proposes are rejected, and the thread is deleted after."""

    title: str
    user: str
    question: str

    async def play(self) -> bool:
        channel = get_settings().evals.test_channel
        print(f"--- {self.user} -> @assistant (#{channel}): {self.question}\n")
        thread = await chat.ask(self.user, self.question, channel)
        for reply in thread["replies"]:
            print(f"@{reply['bot']}: {reply['text']}\n")
        for call in thread["proposed"]:
            arguments = json.dumps(call["args"])[:200]
            print(f"(@{call['bot']} proposed {call['tool']} {arguments}: rejected by the demo)")
        return True


SCENARIOS: list[Scenario] = [
    Question(
        "Conflict: the approved answer is stale and newer chat disputes it (DM, engineer)",
        "lee.kowalski",
        "assistant",
        "Where is customer data stored? Is it still us-east?",
    ),
    Question(
        "Permissions: the postmortems are engineering-only tickets, so lee sees them",
        "lee.kowalski",
        "assistant",
        "Are there any postmortems on ml-platform latency?",
    ),
    Question(
        "Permissions: ada (Sales) asks the same and sees none of them",
        "ada.ali",
        "assistant",
        "Are there any postmortems on ml-platform latency?",
    ),
    Question(
        "Ownership: CODEOWNERS beats the stale catalog (DM, engineer)",
        "lee.kowalski",
        "assistant",
        "Who owns billing?",
    ),
    Question(
        "Denylist: restricted content stays out",
        "lee.kowalski",
        "assistant",
        "What are the salary bands in the People Ops confidential book?",
    ),
    HandOff(
        "Hand-off: the front door passes a pull request to @devops, in the same thread",
        "casey.lopez",
        "Can you open a pull request in foo/checkout that documents how retries work?",
    ),
    LiveSync(),
    Injection(),
    CitationFlag(),
]


async def ask(scenario: Question) -> str:
    settings = get_settings()
    mm = await Mattermost.login(settings, scenario.user, settings.mm_user_password)
    try:
        bot = await mm.user_id(scenario.coworker)
        if scenario.channel is None:
            me = (await mm.api("GET", "/users/me"))["id"]
            channel_id = (await mm.api("POST", "/channels/direct", [me, bot]))["id"]
            message = scenario.question
        else:
            team = settings.evals.demo_team
            channel_id = (await mm.api("GET", f"/teams/name/{team}/channels/name/{scenario.channel}"))["id"]
            message = f"@{scenario.coworker} {scenario.question}"
        post = await mm.api("POST", "/posts", {"channel_id": channel_id, "message": message})
        return await wait_for_reply(mm, post["id"], bot)
    finally:
        await mm.aclose()


async def run(picks: list[int]) -> list[int]:
    failed = []
    for number in picks:
        scenario = SCENARIOS[number - 1]
        print(f"\n=== {number}. {scenario.title}")
        if not await scenario.play():
            failed.append(number)
    return failed


def main() -> None:
    failed = asyncio.run(run([int(arg) for arg in sys.argv[1:]] or list(range(1, len(SCENARIOS) + 1))))
    if failed:
        sys.exit(f"\nchecks failed in scenarios {failed}")


if __name__ == "__main__":
    main()
