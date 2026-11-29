"""What people read in the ``/coworker`` form and its replies (D-71)."""

TITLE = "New coworker"
INTRODUCTION = (
    "Create a coworker for your team from one of our templates. It answers with what the person "
    "asking can see, and in a channel only with what the whole channel can see. Restricted channels, "
    "books and projects can't be picked. You become its owner."
)
SUBMIT = "Create"
LABELS = {
    "base": "Start from",
    "name": "Username",
    "display_name": "Display name",
    "channels": "Where it can be used",
    "spaces": "Wiki books it may search",
    "projects": "Redmine projects it may search",
    "scope_channels": "Channels it may search",
}
HELP = {
    "base": "Its instructions, model and tools come from this template.",
    "name": "The bot's @username: lowercase letters, digits and dashes, 3 to {max} characters.",
    "display_name": "The name people see.",
    "channels": "Leave empty to use it in DMs and every channel except restricted ones.",
    "spaces": "Leave empty for every book you can see. Only books you can see are listed.",
    "projects": "Leave empty for every project you can see.",
    "scope_channels": "Leave empty for every channel you can see.",
}
ERRORS = {
    "name_format": "Use 3 to {max} lowercase letters, digits and dashes, starting with a letter.",
    "name_taken": "@{name} already exists. Pick another username.",
    "display_name": "Give it a display name of at most {max} characters.",
    "base": "Pick one of the templates.",
    "not_visible": "You can't pick {items}: restricted, or not something you can see.",
}
OPENING = "Opening the form..."
CREATED = (
    "Created @{name} ({display_name}) from {base}. You own it. DM it, or add it to a channel it may "
    "be used in. Scope: {scope}."
)
SCOPE_ALL = "everything you can see"
