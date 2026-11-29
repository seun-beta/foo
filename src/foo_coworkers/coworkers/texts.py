"""What people read in the ``/coworker`` form and its replies (D-71, D-78, D-84). Mattermost refuses a
dialog whose labels are longer than ``LABEL_MAX`` characters."""

LABEL_MAX = 24

TITLE = "New coworker"
INTRODUCTION = (
    "Create a coworker for your team from one of our templates. It answers with what the person "
    "asking can see, and in a channel only with what the whole channel can see. Restricted channels, "
    "books and projects can't be picked. Tick what it may do beyond answering: every change runs "
    "with the rights of the person asking, after they click Accept. You become its owner."
)
SUBMIT = "Create"
LABELS = {
    "base": "Start from",
    "name": "Username",
    "display_name": "Display name",
    "channels": "Where it can be used",
    "spaces": "Wiki books it may search",
    "projects": "Redmine projects",
    "scope_channels": "Channels it may search",
    "repos": "Repositories it may read",
    "tickets": "File and update tickets",
    "wiki_edits": "Edit wiki pages",
    "pull_requests": "Open pull requests",
}
HELP = {
    "base": "Its instructions, model and tools come from this template.",
    "name": "The bot's @username: lowercase letters, digits and dashes, 3 to {max} characters.",
    "display_name": "The name people see.",
    "channels": "Leave empty to use it in DMs and every channel except restricted ones.",
    "spaces": "Leave empty for every book you can see. Only books you can see are listed.",
    "projects": "Leave empty for every project you can see.",
    "scope_channels": "Leave empty for every channel you can see.",
    "repos": "Leave empty for every repository you can see.",
    "tickets": "In the projects above. Only if the template allows it.",
    "wiki_edits": "In the books above. Only if the template allows it.",
    "pull_requests": "In the repositories above. Only if the template allows it.",
}
ERRORS = {
    "name_format": "Use 3 to {max} lowercase letters, digits and dashes, starting with a letter.",
    "name_taken": "@{name} already exists. Pick another username.",
    "display_name": "Give it a display name of at most {max} characters.",
    "base": "Pick one of the templates.",
    "not_visible": "You can't pick {items}: restricted, or not something you can see.",
    "not_offered": "The {base} template doesn't allow this.",
}
CAPABILITY_NAMES = {
    "tickets": "file and update tickets",
    "wiki_edits": "edit and create wiki pages",
    "pull_requests": "open draft pull requests and comment",
}
CAN_DO = "It can"
ANSWERS_ONLY = "answer questions only"
USAGE = "Use `/coworker` to create a coworker, or `/coworker pause <name>` / `/coworker resume <name>`."
NO_SUCH_COWORKER = "There's no coworker @{name}."
NOT_OWNER = "Only @{owner}, who owns @{name}, or a system admin can do that."
PAUSED = "Paused @{name}: every tool call is refused until someone runs `/coworker resume {name}`."
RESUMED = "Resumed @{name}."
OPENING = "Opening the form..."
CREATED = (
    "Created @{name} ({display_name}) from {base}. You own it. DM it, or add it to a channel it may "
    "be used in. Scope: {scope}."
)
SCOPE_ALL = "everything you can see"
