"""Text the knowledge layer builds from data: conflict summaries, ownership evidence and stale
reasons. Evidence details and stale reasons are stored: run `crawl --incremental` after a change."""

DISPUTE_SUMMARY = (
    'Chat, {latest:%Y-%m-%d}: "{quote}" (the latest of {count} chat thread(s) that question or '
    'dispute the item below; what chat says is not an approved answer). Disputed item: "{title}" '
    "({source}, updated {updated:%Y-%m-%d}){state}."
)
DISPUTE_STALE = "; stale: {reason}"
RUNBOOK_SUMMARY = 'Wiki "{title}" (updated {updated:%Y-%m-%d}{state}) disagrees with the repo {repo}: {parts}'
RUNBOOK_STALE = "; stale: {reason}"
RUNBOOK_PART = "{kind}: the wiki says '{wiki}' but {path} says '{repo}'"
RUNBOOK_PARTS_JOINER = "; "
OWNER_SUMMARY = "Owner of {entity} disagrees: {claims}"
OWNER_CLAIM = "{who} ({kinds}{state})"
OWNER_CLAIM_STALE = ", stale"
OWNER_CLAIMS_JOINER = " vs "
CODEOWNERS_DETAIL = "CODEOWNERS of {repo}: @{owner}"
README_DETAIL = "README of {repo}: owned by {who}"
CATALOG_DETAIL = "{title}{note}: {service} owned by {who}"
CATALOG_NOTE = " ({reason})"
ASSIGNEE_DETAIL = "assigned {title}"
CHAT_SAYS_DETAIL = "chat says: {line}"
CHAT_DISPUTES_DETAIL = "chat disputes: {line}"
TEAM_CHANNEL_DETAIL = "team channel ~{team} exists (last active {active:%Y-%m-%d})"
STALE_DETAIL = "{detail} [stale: {reasons}]"
STALE_REASONS_JOINER = "; "
STALE_DISSOLVED = "{who} was dissolved"
STALE_NO_SUCH_TEAM = "no team or channel named {who} exists"
STALE_CONTRADICTED = "contradicted by the repo's CODEOWNERS"
REVIEWED_LONG_AGO = "last reviewed {when}"
NOT_UPDATED_SINCE = "not updated since {updated:%Y-%m-%d}"
OWNERSHIP_UNCLEAR = (
    "Ownership of {entity!r} is unclear: every team claim found rests on stale evidence "
    "({candidates}), so don't name any of them as the owner. Ask in ~{ask_in}."
)
OWNERSHIP_UNCLEAR_JOINER = ", "

# A document's context line: where it lives, in the words people search with. It heads
# every chunk, so it is embedded and keyword-indexed with the text.
CONTEXT_WIKI = "Wiki page · {book}"
CONTEXT_WIKI_CHAPTER = "Wiki page · {book} › {chapter}"
CONTEXT_TICKET = "Redmine {tracker} ticket · project {project}"
CONTEXT_REPO_FILE = "Repo file · {repo}"
CONTEXT_PULL = "Pull request · {repo}"
CONTEXT_THREAD = "Chat thread · ~{channel} ({display_name})"
