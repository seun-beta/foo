"""What the model reads about our MCP servers: the Langfuse text prompts
``mcp/<server>/instructions`` and ``mcp/<server>/<tool>`` (one per tool, its description)."""

from __future__ import annotations

KNOWLEDGE_INSTRUCTIONS = """\
Foo Corp's company knowledge: wiki, tickets, code and chat. Cite every fact with the result's citation URL. When sources conflict or are stale, show both sides; never pick one silently.
"""


KNOWLEDGE_FIND_CONFLICTS = """\
Find sources that disagree about a topic (for example an old policy and a newer
one). Show the user every side with its citation and date.
"""


KNOWLEDGE_GET_DOCUMENT = """\
Read the full text of one result from search_knowledge, by its doc_id.
"""


KNOWLEDGE_ROUTE_REQUEST = """\
Where to send a request about a service, repo or area: the owning team and its
Mattermost channel.
"""


KNOWLEDGE_SEARCH_KNOWLEDGE = """\
Search Foo Corp's wiki, tickets, code and chat. Returns results with a citation
URL, last update, owner, who can see each one, and stale or conflict flags.
"""


KNOWLEDGE_WHO_OWNS = """\
Who owns a service, repo or area, with the evidence for each claim. Several
claims mean the evidence disagrees: say so.
"""


REDMINE_INSTRUCTIONS = """\
File Redmine tickets on behalf of the user who asked.
"""


REDMINE_CREATE_TICKET = """\
File a Redmine ticket as the user who asked. ``project`` is the Redmine project
identifier (for example ``it``). The user must approve the call first.
"""


PROMPTS: dict[str, str] = {
    "mcp/knowledge/instructions": KNOWLEDGE_INSTRUCTIONS,
    "mcp/knowledge/find_conflicts": KNOWLEDGE_FIND_CONFLICTS,
    "mcp/knowledge/get_document": KNOWLEDGE_GET_DOCUMENT,
    "mcp/knowledge/route_request": KNOWLEDGE_ROUTE_REQUEST,
    "mcp/knowledge/search_knowledge": KNOWLEDGE_SEARCH_KNOWLEDGE,
    "mcp/knowledge/who_owns": KNOWLEDGE_WHO_OWNS,
    "mcp/redmine/instructions": REDMINE_INSTRUCTIONS,
    "mcp/redmine/create_ticket": REDMINE_CREATE_TICKET,
}
