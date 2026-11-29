"""The security checks' text, from ``prompts/security/messages.yaml`` (D-54): refusals and
notes in tool results and the citation check's reply. The classifier's prompt is in
Langfuse (``security/classifier``, D-75)."""

from __future__ import annotations

from dataclasses import dataclass

from foo_coworkers.prompts import read_yaml


@dataclass(frozen=True)
class SecurityMessages:
    """``prompts/security/messages.yaml``; placeholders in braces are filled with ``str.format``."""

    rate_limited: str
    rate_limit_who: dict[str, str]  # "user" / "coworker" -> {who}
    rate_limit_retry: dict[str, str]  # "minute" / "day" -> {retry}
    withheld_title: dict[str, str]  # "injection" / "sensitive" -> the screened item's title
    withheld_text: dict[str, str]  # "injection" / "sensitive" -> the screened item's text
    sensitive_kinds: dict[str, str]  # the classifier's categories -> {kind}
    citation_flag: str


MESSAGES = SecurityMessages(**read_yaml("security/messages.yaml"))
