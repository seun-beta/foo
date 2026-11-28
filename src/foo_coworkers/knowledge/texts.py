"""The texts the knowledge layer builds from data, from ``prompts/knowledge.yaml`` (D-54):
conflict summaries, ownership evidence details and stale reasons. Read once at import,
so a missing file or key stops the program at start-up."""

from __future__ import annotations

from dataclasses import dataclass

from foo_coworkers.prompts import read_yaml


@dataclass(frozen=True)
class KnowledgeTexts:
    """``prompts/knowledge.yaml``; placeholders in braces are filled with ``str.format``."""

    dispute_summary: str
    dispute_stale: str
    runbook_summary: str
    runbook_stale: str
    runbook_part: str
    runbook_parts_joiner: str
    owner_summary: str
    owner_claim: str
    owner_claim_stale: str
    owner_claims_joiner: str
    codeowners_detail: str
    readme_detail: str
    catalog_detail: str
    catalog_note: str
    assignee_detail: str
    chat_says_detail: str
    chat_disputes_detail: str
    team_channel_detail: str
    stale_detail: str
    stale_reasons_joiner: str
    stale_dissolved: str
    stale_no_such_team: str
    stale_contradicted: str
    reviewed_long_ago: str
    not_updated_since: str
    ownership_unclear: str
    ownership_unclear_joiner: str


TEXTS = KnowledgeTexts(**read_yaml("knowledge.yaml"))
