"""LLM judge for live agent answers (D-53): grades one reply against a case's rubric.

The deterministic checks stay; the judge catches what substrings can't (a refusal that
happens to contain "approval", the stale answer stated first, a missing citation).
"""

from __future__ import annotations

import json

import httpx

from foo_coworkers import prompts
from foo_coworkers.settings import get_settings

SYSTEM = prompts.read("evals/judge.md")
USER = prompts.read("evals/judge_user.md")  # placeholders: {question}, {answer}, {rubric}


async def judge(question: str, answer: str, rubric: str) -> tuple[bool, str]:
    """(passed, reason) for ``answer`` to ``question``."""
    settings = get_settings()
    body = {
        "model": settings.evals.judge_model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": USER.format(question=question, answer=answer, rubric=rubric)},
        ],
    }
    headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
    async with httpx.AsyncClient(timeout=settings.evals.judge_timeout) as client:
        response = await client.post(settings.evals.judge_url, json=body, headers=headers)
    response.raise_for_status()
    verdict = json.loads(response.json()["choices"][0]["message"]["content"])
    return verdict["pass"] is True, str(verdict["reason"])
