import pytest
from fastmcp import FastMCP

from foo_coworkers import prompts
from foo_coworkers.mcp import bookstack_server, gitea_server, knowledge_server, redmine_server
from foo_coworkers.setup.mcp import SERVERS

BUILT = {
    "foo-knowledge": ("knowledge", knowledge_server.build_server),
    "foo-redmine": ("redmine", redmine_server.build_server),
    "foo-gitea": ("gitea", gitea_server.build_server),
    "foo-bookstack": ("bookstack", bookstack_server.build_server),
}
# What the model fills in; ctx, headers and the tools object are injected.
PARAMETERS = {
    "search_knowledge": {"query"},
    "find_coworker": set(),
    "create_ticket": {"project", "subject", "description"},
    "update_ticket": {"issue_id", "notes", "status", "assignee"},
    "get_file": {"repo", "path"},
    "open_pull_request": {"repo", "title", "body", "files"},
    "update_page": {"page_id", "find", "replace", "reason"},
    "create_page": {"book", "name", "markdown", "chapter"},
}


async def descriptions(server: FastMCP) -> dict[str, str]:
    return {tool.name: tool.description or "" for tool in await server.list_tools()}


@pytest.mark.parametrize("name", sorted(SERVERS))
async def test_each_server_serves_its_registered_tools_with_their_prompts(name: str) -> None:
    prefix, build = BUILT[name]
    server = build()
    assert server.instructions == prompts.text(f"mcp/{prefix}/instructions")
    tools = await descriptions(server)
    assert set(tools) == set(SERVERS[name].tools)
    assert tools == {tool: prompts.text(f"mcp/{prefix}/{tool}") for tool in tools}


async def test_injected_parameters_are_not_in_the_tool_schemas() -> None:
    schemas = {
        tool.name: set(tool.parameters["properties"])
        for _, build in BUILT.values()
        for tool in await build().list_tools()
    }
    assert {tool: schemas[tool] for tool in PARAMETERS} == PARAMETERS
