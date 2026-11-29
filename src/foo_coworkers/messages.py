"""Text the model reads in our tool results: refusals, the audience note (D-18), tickets, the
stale-runbook report. Placeholders in braces are filled with ``str.format``."""

UNKNOWN_COWORKER = "Refused: this agent is not a registered coworker."
NO_TRUSTED_CONTEXT = "Refused: this call has no trusted Mattermost context."
UNKNOWN_CHANNEL = "Refused: unknown channel."
RESTRICTED_CHANNEL = "Refused: AI tools may not be used in this channel (restricted)."
AUDIENCE_NOTE = (
    "{held_back} more result(s) exist that not everyone in this {where} can see, so they are not "
    "shown here. Tell the user to ask in a direct message with this assistant to see them."
)
AUDIENCE_WHERE = {
    "D": "channel",
    "G": "channel",
    "P": "channel",
    "O": "public channel",
}
NO_DOCUMENT = "No document {doc_id!r} is available to you here."
NO_OWNER = "No owner is known for {entity!r}."
TICKET_PROJECT_OUT_OF_SCOPE = "Refused: this coworker may not file tickets in {project!r}."
TICKET_PROJECT_RESTRICTED = "Refused: {project!r} is a restricted project."
TICKET_IN_PROGRESS = "Refused: the same ticket is being filed right now."
TICKET_ALREADY_FILED = "Already filed: {previous} (this exact request was filed before, so not filed again)."
TICKET_REFUSED_BY_REDMINE = "Refused by Redmine: {error}"
REDMINE_SAID = "Redmine said {status}: {body}"
TICKET = "Ticket #{issue_id}: {url}/issues/{issue_id}"
TICKET_FILED = "Filed {ticket}"
STALE_REPORT_NONE = "**{display_name}: weekly runbook check.** No stale runbooks found."
STALE_REPORT_INTRO = (
    "**{display_name}: weekly runbook check.** {count} runbook(s) look stale. Owners, please review "
    "and update them. Reply in this thread and @mention me to compare a page with the repo's "
    "docs/runbook.md."
)
STALE_REPORT_TABLE = "| Runbook | Owner | Last updated | Why it looks stale |\n|---|---|---|---|"
STALE_REPORT_ROW = "| [{title}]({url}) | {owner} | {updated_at:%Y-%m-%d} | {reason} |"
STALE_REPORT_UNKNOWN_OWNER = "unknown"
