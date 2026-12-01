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
URL and a ready markdown ``link``, last update, owner, who can see each one, and
stale or conflict flags.

Write ``query`` as search keywords in the words the sources use, not the person's
sentence: the subject, plus the kind of item and the place if you can tell. Every item
is stored under a first line saying where it lives:
- "Wiki page · <book> › <chapter>": policies, how-tos, runbooks, catalogs;
- "Redmine <tracker> ticket · project <project>": requests, bugs, approvals;
- "Repo file · <owner>/<repo>" and "Pull request · <owner>/<repo>": code, READMEs,
  CODEOWNERS, docs;
- "Chat thread · ~<channel> (<channel name>)": earlier questions and answers.
For example "who do I ask to get a new monitor?" becomes "monitor hardware request
ticket". If the results miss, search again with other words (a synonym, the kind of
item, the team or channel).
"""


KNOWLEDGE_WHO_OWNS = """\
Who owns a service, repo or area, with the evidence for each claim. Several
claims mean the evidence disagrees: say so.
"""


KNOWLEDGE_FIND_COWORKER = """\
List the other coworkers people can ask, with what each one is for and where it can be
used. Use it when a request fits another coworker better, then tell the person which one
to ask and where.
"""


REDMINE_INSTRUCTIONS = """\
File and update Redmine tickets as the user who asked. Redmine's own permissions decide
what they may do. Every call waits for the user to click Accept.
"""


REDMINE_CREATE_TICKET = """\
File a Redmine ticket as the user who asked. ``project`` is the Redmine project
identifier (for example ``it``); a refusal lists the projects this coworker may use.
"""


REDMINE_UPDATE_TICKET = """\
Update a Redmine ticket as the user who asked: add a comment (``notes``), change the
``status`` (by name, for example "In Progress" or "Closed") and/or reassign it
(``assignee``: a username). Give at least one. ``issue_id`` is the ticket number.
"""


GITEA_INSTRUCTIONS = """\
Read and change Gitea repositories as the user who asked; Gitea's own permissions decide.
``repo`` is "<owner>/<name>" or just the name for the company org. Pull requests are
opened as drafts for people to review and merge; changes wait for the user to click Accept.
"""


GITEA_GET_FILE = """\
Read one file from a repository's default branch, live.
"""


GITEA_LIST_PULL_REQUESTS = """\
List a repository's pull requests (``state``: open, closed or all), oldest first, with
author and dates.
"""


GITEA_GET_PULL_REQUEST = """\
Read one pull request: description, changed files and the diff.
"""


GITEA_OPEN_PULL_REQUEST = """\
Open a draft pull request against the repository's default branch. ``files`` holds each
changed or new file with its full new content (``path``, ``content``). Keep changes small;
explain what and why in ``body``.
"""


GITEA_COMMENT_ON_PULL_REQUEST = """\
Add a comment to a pull request, as the user who asked.
"""


BOOKSTACK_INSTRUCTIONS = """\
Edit and create wiki pages for the user who asked, only where they may edit themselves.
Every change waits for the user to click Accept.
"""


BOOKSTACK_UPDATE_PAGE = """\
Change a wiki page by replacing one exact piece of its text. ``page_id`` is the number at
the end of a result's doc_id ("bookstack:page:<page_id>"); read the page first with
get_document. ``find`` must appear exactly once in the page; ``replace`` is the new text;
``reason`` says why, in a few words.
"""


BOOKSTACK_CREATE_PAGE = """\
Create a wiki page in a book (``book``: the book's slug from a result's container, for
example "it"), optionally inside a chapter (by name), with markdown content.
"""


PROMPTS: dict[str, str] = {
    "mcp/knowledge/instructions": KNOWLEDGE_INSTRUCTIONS,
    "mcp/knowledge/find_conflicts": KNOWLEDGE_FIND_CONFLICTS,
    "mcp/knowledge/find_coworker": KNOWLEDGE_FIND_COWORKER,
    "mcp/knowledge/get_document": KNOWLEDGE_GET_DOCUMENT,
    "mcp/knowledge/route_request": KNOWLEDGE_ROUTE_REQUEST,
    "mcp/knowledge/search_knowledge": KNOWLEDGE_SEARCH_KNOWLEDGE,
    "mcp/knowledge/who_owns": KNOWLEDGE_WHO_OWNS,
    "mcp/redmine/instructions": REDMINE_INSTRUCTIONS,
    "mcp/redmine/create_ticket": REDMINE_CREATE_TICKET,
    "mcp/redmine/update_ticket": REDMINE_UPDATE_TICKET,
    "mcp/gitea/instructions": GITEA_INSTRUCTIONS,
    "mcp/gitea/get_file": GITEA_GET_FILE,
    "mcp/gitea/list_pull_requests": GITEA_LIST_PULL_REQUESTS,
    "mcp/gitea/get_pull_request": GITEA_GET_PULL_REQUEST,
    "mcp/gitea/open_pull_request": GITEA_OPEN_PULL_REQUEST,
    "mcp/gitea/comment_on_pull_request": GITEA_COMMENT_ON_PULL_REQUEST,
    "mcp/bookstack/instructions": BOOKSTACK_INSTRUCTIONS,
    "mcp/bookstack/update_page": BOOKSTACK_UPDATE_PAGE,
    "mcp/bookstack/create_page": BOOKSTACK_CREATE_PAGE,
}
