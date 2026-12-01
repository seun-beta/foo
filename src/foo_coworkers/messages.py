"""Text the model reads in our tool results: refusals, the audience note (D-18), write results
(D-79) and routing (D-77). Placeholders in braces are filled with ``str.format``."""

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
# Writes (D-79): every result names what changed with a markdown link.
TARGET_OUT_OF_SCOPE = "Refused: this coworker may not act in {container!r}. It may act in: {allowed}."
TARGET_RESTRICTED = "Refused: {container!r} is restricted."
NOTHING = "nothing in this system"
WRITE_IN_PROGRESS = "Refused: the same change is being made right now."
ALREADY_DONE = "Already done: {previous} (this exact request was made before, so it was not repeated)."
REFUSED_BY = "Refused by {system}: {error}"
SOURCE_SAID = "{status}: {body}"

TICKET_FILED = "Filed [#{issue_id} {subject}]({url})."
TICKET_UPDATED = "Updated [#{issue_id} {subject}]({url}): {changes}."
TICKET_PROJECT_NOT_VISIBLE = "Refused: project {project!r} doesn't exist or you can't see it in Redmine."
TICKET_NOT_VISIBLE = "Refused: ticket #{issue_id} doesn't exist or you can't see it."
TICKET_NO_CHANGE = "Refused: give a comment, a status or an assignee to change."
TICKET_UNKNOWN_STATUS = "Refused: no status {status!r}. Statuses: {statuses}."
TICKET_UNKNOWN_USER = "Refused: no Redmine user {login!r}."

GITEA_NO_ACCOUNT = "Refused: {username} has no Gitea account, so can't read or change repositories."
GITEA_NOT_VISIBLE = "Refused: {what} doesn't exist or you can't see it."
GITEA_AUDIENCE = (
    "Refused: not everyone in this channel can read {repo}. Ask in a direct message with this "
    "coworker instead."
)
GITEA_FILE = "[{repo}: {path}]({url}) at {ref}:\n\n{content}"
GITEA_TRUNCATED = "\n[... cut at {chars} characters]"
GITEA_NO_PULLS = "No {state} pull requests in [{repo}]({url})."
GITEA_PULL_ROW = (
    "- [#{number} {title}]({url}) by {author}, opened {created:%Y-%m-%d}, updated {updated:%Y-%m-%d}"
)
GITEA_PULL = (
    "[{repo}#{number} {title}]({url}) by {author} ({state}), {base} <- {head}\n\n{body}\n\n"
    "Files changed: {files}\n\nDiff:\n{diff}"
)
GITEA_PR_OPENED = "Opened draft pull request [{repo}#{number} {title}]({url}) from branch {branch}."
GITEA_COMMENTED = "Commented on [{repo}#{number}]({url})."

PAGE_NOT_VISIBLE = "Refused: page {page_id} doesn't exist or you can't see it."
PAGE_NO_RIGHT = "Refused: {username} may not {action} {what} in BookStack."
PAGE_FIND_COUNT = (
    "Refused: the text to replace appears {count} times in the page; it must appear exactly once."
)
PAGE_UNKNOWN_BOOK = "Refused: no book {book!r}."
PAGE_UNKNOWN_CHAPTER = "Refused: no chapter {chapter!r} in {book!r}."
PAGE_UPDATED = "Updated [{name}]({url}): {reason}. Requested by {username}."
PAGE_CREATED = "Created [{name}]({url}). Requested by {username}."

# Routing (D-77)
NO_COWORKERS = "No other coworker can be used here."
COWORKER_ROW = "- @{name} ({display_name}): {routing} Can be used: {where}."
PAUSED = "Refused: @{name} is paused by its owner."
