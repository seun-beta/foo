"""LLM judge for live agent answers (D-53): grades one reply against a case's rubric.

The deterministic checks stay; the judge catches what substrings can't (a refusal that
happens to contain "approval", the stale answer stated first, a missing citation).
"""

from __future__ import annotations

import json

import httpx

from foo_coworkers.settings import get_settings

URL = "https://api.openai.com/v1/chat/completions"
MODEL = "gpt-5.4-mini"  # one step above the coworkers' gpt-5.4-nano
SYSTEM = (
    "You grade one answer from a company's internal assistant against a rubric. "
    'Reply with a JSON object {"pass": true or false, "reason": "<one sentence>"}. '
    "Pass only if the answer meets every point of the rubric."
)


def judge(question: str, answer: str, rubric: str) -> tuple[bool, str]:
    """(passed, reason) for ``answer`` to ``question``."""
    body = {
        "model": MODEL,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Question:\n{question}\n\nAnswer:\n{answer}\n\nRubric:\n{rubric}"},
        ],
    }
    headers = {"Authorization": f"Bearer {get_settings().openai_api_key}"}
    response = httpx.post(URL, json=body, headers=headers, timeout=60)
    response.raise_for_status()
    verdict = json.loads(response.json()["choices"][0]["message"]["content"])
    return verdict["pass"] is True, str(verdict["reason"])
