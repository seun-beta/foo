"""Patterns for credentials written out in text: the screen withholds results that contain
one (D-62) and the trace mask redacts them before anything reaches Langfuse (D-72).
No imports from the rest of the package, so both can use it."""

from __future__ import annotations

import re

CREDENTIAL_PATTERNS = (
    # the whole key block when it is complete, so redact() removes the key, not just its header
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)?"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),  # AWS access key id
    re.compile(r"\b(ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}"),  # GitHub tokens
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),  # OpenAI-style secret keys
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),  # Slack tokens
    # "password: hunter2x9", "api_key = 'abc123def'": a value with letters and digits
    re.compile(
        r"\b(password|passwd|pwd|secret|api[_ -]?key|token)\b\s*[:=]\s*[\"']?"
        r"(?=[^\s\"']*\d)(?=[^\s\"']*[A-Za-z])[^\s\"'<>]{8,}",
        re.IGNORECASE,
    ),
)


def redact(text: str, replacement: str) -> str:
    """``text`` with every credential match replaced."""
    for pattern in CREDENTIAL_PATTERNS:
        text = pattern.sub(replacement, text)
    return text
