"""Operational claims in runbooks, for comparing a wiki runbook with its repo (D-47).

A wiki page ``Runbook: <svc>`` and the repo ``foo/<svc>`` files ``docs/runbook.md``
and ``docs/credentials.md`` can each state how to restart the service and where its
credentials are. A claim is the first matching pattern of its kind; two documents
disagree on a kind when both state it and the matched text differs, e.g.

    restart:     SSH to `sessions-01.dc1.foo.internal`  vs  kubectl rollout restart deploy/sessions
    credentials: old password manager vault "sessions-prod"  vs  IT Helpdesk project

A page that only points at the other ("see docs/credentials.md") states no claim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "restart": (
        re.compile(r"SSH to `?[\w.-]+`?", re.IGNORECASE),
        re.compile(r"kubectl rollout restart [\w/-]+"),
    ),
    "credentials": (
        re.compile(r"old password manager vault \"[^\"]+\"", re.IGNORECASE),
        re.compile(r"IT Helpdesk project", re.IGNORECASE),
    ),
}
REPO_FILES = ("docs/runbook.md", "docs/credentials.md")


@dataclass(frozen=True)
class Claim:
    value: str  # the matched text, compared between documents
    line: str  # the line it was found in, for quoting


@dataclass(frozen=True)
class Disagreement:
    kind: str
    wiki: Claim
    repo: Claim


def claims(body: str) -> dict[str, Claim]:
    found: dict[str, Claim] = {}
    for line in body.splitlines():
        for kind, patterns in PATTERNS.items():
            if kind in found:
                continue
            for pattern in patterns:
                match = pattern.search(line)
                if match:
                    found[kind] = Claim(match.group(0), line.strip().lstrip("-* ").strip())
                    break
    return found


def disagreements(wiki_body: str, repo_body: str) -> list[Disagreement]:
    wiki, repo = claims(wiki_body), claims(repo_body)
    return [
        Disagreement(kind, wiki[kind], repo[kind])
        for kind in PATTERNS
        if kind in wiki and kind in repo and wiki[kind].value != repo[kind].value
    ]
