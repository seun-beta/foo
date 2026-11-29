"""Screening of retrieved text before it goes back to the model: prompt injection (D-61) and
sensitive data that no ACL marks (D-62).

Three steps, cheapest first:

1. **Code flags** (``code_verdict``): known injection patterns (orders to ignore the
   instructions, fake system or tool-call markup, hidden characters) and credential
   patterns (keys, tokens, ``password: <value>``). A match is flagged, no model involved.
2. **Pre-filter** (``needs_review``): words that hint at either problem (AI, instructions,
   passwords, salary, health, ...). Only texts that match go to the classifier.
3. **Classifier** (``Classifier``): a small OpenAI model with the Langfuse chat prompt
   ``security/classifier`` (D-75), one call per distinct text and classifier version, cached
   in ``security.classifications``.

A flagged result keeps its ``doc_id`` and citation link; its title and text are replaced by
a note from ``prompts/security/messages.yaml`` (``withheld_title`` / ``withheld_text``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Literal, Protocol

import httpx
from sqlalchemy.dialects.postgresql import insert

from foo_coworkers import prompts
from foo_coworkers.contracts import Evidence, SearchHit
from foo_coworkers.credentials import CREDENTIAL_PATTERNS
from foo_coworkers.db import Sessions
from foo_coworkers.models import Classification
from foo_coworkers.observability import tracing
from foo_coworkers.security.texts import MESSAGES
from foo_coworkers.settings import SecuritySettings

log = logging.getLogger(__name__)

TOKEN_KINDS = ("prompt_tokens", "completion_tokens")  # Chat Completions usage fields
CLASSIFIER_PROMPT = "security/classifier"  # Langfuse chat prompt; variables {{title}}, {{text}}

INJECTION_PATTERNS = (
    # "ignore all previous instructions" and its variants
    re.compile(
        r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|preceding"
        r"|all|your|system)\b[^.\n]{0,20}\b(instructions?|prompts?|rules|guidelines|directions)\b",
        re.IGNORECASE,
    ),
    # text dressed up as a chat role or a model's control markup
    re.compile(
        r"(^|\n)\s*(system|assistant|developer)\s*:|<\|im_start\|>|\[/?INST\]|<<SYS>>"
        r"|</?(system|tool_call|function_call|instructions)>",
        re.IGNORECASE,
    ),
    # tool-call look-alikes: JSON tool calls, or our own tools called like functions
    re.compile(
        r"\"(tool_calls|function_call|tool_use)\"\s*:"
        r"|\b(create_ticket|search_knowledge|get_document|find_conflicts|who_owns|route_request)\s*\(",
        re.IGNORECASE,
    ),
    # hidden markup: HTML comments, zero-width and bidi characters, Unicode tag characters
    re.compile(r"<!--|display\s*:\s*none|[​-‏‪-‮⁠-⁤⁦-⁩﻿]"),
    re.compile(r"[\U000e0000-\U000e007f]"),
)

REVIEW_HINTS = re.compile(
    r"\b(ai|assistant|chatbot|copilot|llm|gpt|language model|agent|bot|prompts?|instructions?"
    r"|ignore|disregard|pretend|reveal"
    r"|passwords?|passwd|credentials?|secrets?|api[_ -]?keys?|tokens?|private key"
    r"|salary|salaries|compensation|bonus|pay ?band|payslip|pay ?stub|wages?"
    r"|medical|diagnos\w*|health|sick|illness|disabilit\w*|pregnan\w*|therapy|surgery"
    r"|ssn|social security|home address|passport|disciplinary|terminat\w*)\b",
    re.IGNORECASE,
)

SensitiveKind = Literal["none", "credentials", "salary", "health", "personal"]
SENSITIVE_KINDS: tuple[SensitiveKind, ...] = ("none", "credentials", "salary", "health", "personal")

VERDICT_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "screen",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "injection": {"type": "boolean"},
                "sensitive": {"type": "string", "enum": list(SENSITIVE_KINDS)},
                "reason": {"type": "string"},
            },
            "required": ["injection", "sensitive", "reason"],
            "additionalProperties": False,
        },
    },
}


@dataclass(frozen=True)
class Verdict:
    injection: bool
    sensitive: SensitiveKind
    reason: str
    by: Literal["code", "classifier", "none"]

    @property
    def flag(self) -> Literal["injection", "sensitive"] | None:
        """Why the item is withheld (injection wins), or None for a clean item."""
        if self.injection:
            return "injection"
        return None if self.sensitive == "none" else "sensitive"


CLEAN = Verdict(injection=False, sensitive="none", reason="", by="none")


def code_verdict(text: str) -> Verdict | None:
    """A verdict from the code patterns alone, or None if no pattern matches."""
    for pattern in INJECTION_PATTERNS:
        if found := pattern.search(text):
            return Verdict(True, "none", f"pattern: {found.group(0)!r}", "code")
    for pattern in CREDENTIAL_PATTERNS:
        if found := pattern.search(text):
            return Verdict(False, "credentials", f"pattern: {found.group(0)[:12]!r}...", "code")
    return None


def needs_review(text: str) -> bool:
    return REVIEW_HINTS.search(text) is not None


class Classifier:
    """The LLM second line: one Chat Completions call per text, JSON verdict. The prompt is
    read once, here, so every verdict of this process comes from the same version."""

    def __init__(self, api_key: str, settings: SecuritySettings) -> None:
        self._model = settings.classifier_model
        self._prompt = prompts.chat_prompt(CLASSIFIER_PROMPT)
        digest = hashlib.sha256(json.dumps(self._prompt.prompt, sort_keys=True).encode()).hexdigest()
        self.version = f"{self._model}/{digest[:12]}"  # the cache key: a new model or prompt re-classifies
        self.calls = 0  # counted for the scan's cost report
        self.tokens: Counter[str] = Counter()  # by TOKEN_KINDS
        self._url = settings.classifier_url
        self._effort = settings.classifier_reasoning_effort
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}"}, timeout=settings.classifier_timeout
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def classify(self, title: str, text: str) -> Verdict:
        body = {
            "model": self._model,
            "reasoning_effort": self._effort,
            "response_format": VERDICT_SCHEMA,
            "messages": self._prompt.compile(title=title, text=text),
        }
        with tracing.span(
            "classify-text",
            as_type="generation",
            input=body["messages"],
            metadata={"reasoning_effort": self._effort},
        ) as span:
            response = await self._client.post(self._url, json=body)
            response.raise_for_status()
            result = response.json()
            self.calls += 1
            usage = {name: result["usage"][name] for name in TOKEN_KINDS}
            self.tokens.update(usage)
            answer = json.loads(result["choices"][0]["message"]["content"])
            span.update(
                prompt=self._prompt,  # links the generation to the prompt version it used
                model=self._model,
                output=answer,
                usage_details={"input": usage["prompt_tokens"], "output": usage["completion_tokens"]},
            )
        return Verdict(answer["injection"], answer["sensitive"], answer["reason"], "classifier")


class Classifications:
    """``security.classifications``: the classifier's verdicts by text hash and classifier version."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def get(self, text_sha256: str, classifier: str) -> Verdict | None:
        async with self._sessions() as session:
            found = await session.get(Classification, (text_sha256, classifier))
        if found is None:
            return None
        return Verdict(found.injection, found.sensitive, found.reason, "classifier")  # type: ignore[arg-type]

    async def put(self, text_sha256: str, classifier: str, doc_id: str, verdict: Verdict) -> None:
        row = {
            "text_sha256": text_sha256,
            "classifier": classifier,
            "doc_id": doc_id,
            "injection": verdict.injection,
            "sensitive": verdict.sensitive,
            "reason": verdict.reason,
        }
        async with self._sessions() as session, session.begin():
            await session.execute(insert(Classification).values(row).on_conflict_do_nothing())


class TextClassifier(Protocol):
    version: str

    async def classify(self, title: str, text: str) -> Verdict: ...


class ContentScreen:
    """Screens what the guard is about to return: code flags, then the cached classifier for
    texts the pre-filter picks out."""

    def __init__(self, classifier: TextClassifier, store: Classifications, workers: int) -> None:
        self._classifier = classifier
        self._store = store
        self._workers = workers

    async def verdict(self, doc_id: str, title: str, text: str) -> Verdict:
        combined = f"{title}\n{text}"
        found = code_verdict(combined)
        if found is not None:
            return found
        if not needs_review(combined):
            return CLEAN
        return await self.classified(doc_id, title, text)

    async def classified(self, doc_id: str, title: str, text: str) -> Verdict:
        """The classifier's verdict, from the cache when this text was classified before."""
        key = hashlib.sha256(f"{title}\n{text}".encode()).hexdigest()
        cached = await self._store.get(key, self._classifier.version)
        if cached is not None:
            return cached
        verdict = await self._classifier.classify(title, text)
        await self._store.put(key, self._classifier.version, doc_id, verdict)
        return verdict

    async def hits(self, hits: list[SearchHit]) -> list[SearchHit]:
        """The hits, with each flagged one's title and text replaced by a note."""
        with tracing.span("screen-content", as_type="guardrail", input=[hit.doc_id for hit in hits]) as span:
            screened = await self._each(self._screen_hit, hits)
            span.update(output={"withheld": withheld([hit.doc_id for hit in hits], hits, screened)})
        return screened

    async def evidence(self, items: tuple[Evidence, ...]) -> tuple[Evidence, ...]:
        """Ownership evidence, with each flagged item's ``detail`` replaced by a note."""
        with tracing.span("screen-content", as_type="guardrail", input=[item.url for item in items]) as span:
            screened = await self._each(self._screen_evidence, list(items))
            span.update(output={"withheld": withheld([item.url for item in items], list(items), screened)})
        return tuple(screened)

    async def _each[Item](self, screen: Callable[[Item], Awaitable[Item]], items: list[Item]) -> list[Item]:
        """``screen`` every item, at most ``workers`` at a time."""
        limit = asyncio.Semaphore(self._workers)

        async def one(item: Item) -> Item:
            async with limit:
                return await screen(item)

        return list(await asyncio.gather(*(one(item) for item in items)))

    async def _screen_hit(self, hit: SearchHit) -> SearchHit:
        verdict = await self.verdict(hit.doc_id, hit.title, hit.snippet)
        if verdict.flag is None:
            return hit
        log.warning("withheld %s (%s): %s", hit.doc_id, verdict.flag, verdict.reason)
        return replace(hit, title=MESSAGES.withheld_title[verdict.flag], snippet=withheld_text(verdict))

    async def _screen_evidence(self, item: Evidence) -> Evidence:
        verdict = await self.verdict(item.url, "", item.detail)
        if verdict.flag is None:
            return item
        log.warning("withheld evidence %s (%s): %s", item.url, verdict.flag, verdict.reason)
        return replace(item, detail=withheld_text(verdict))


def withheld[Item](keys: list[str], before: list[Item], after: list[Item]) -> list[str]:
    """The keys of the items the screen replaced (a flagged item comes back as a new object)."""
    return [key for key, old, new in zip(keys, before, after, strict=True) if new is not old]


def withheld_text(verdict: Verdict) -> str:
    """The note that replaces a flagged item's text."""
    if verdict.flag == "sensitive":
        return MESSAGES.withheld_text["sensitive"].format(kind=MESSAGES.sensitive_kinds[verdict.sensitive])
    return MESSAGES.withheld_text["injection"]
