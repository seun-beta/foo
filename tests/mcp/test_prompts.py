"""What the model reads about our MCP servers comes from prompts/mcp/*.yaml."""

from fastmcp import FastMCP

from foo_coworkers.mcp import knowledge_server, redmine_server
from foo_coworkers.prompts import server_prompts


async def descriptions(server: FastMCP) -> dict[str, str]:
    return {tool.name: tool.description or "" for tool in await server.list_tools()}


async def test_knowledge_server_reads_its_prompts() -> None:
    server = knowledge_server.build_server()
    assert server.instructions == server_prompts("knowledge").instructions
    assert await descriptions(server) == server_prompts("knowledge").tools


async def test_redmine_server_reads_its_prompts() -> None:
    server = redmine_server.build_server()
    assert server.instructions == server_prompts("redmine").instructions
    assert await descriptions(server) == server_prompts("redmine").tools


async def test_injected_parameters_are_not_in_the_tool_schemas() -> None:
    """The model only sees the tool's own arguments; headers, context and dependencies are injected."""
    tools = {tool.name: tool for tool in await knowledge_server.build_server().list_tools()}
    assert set(tools["search_knowledge"].parameters["properties"]) == {"query"}
    redmine = {tool.name: tool for tool in await redmine_server.build_server().list_tools()}
    assert set(redmine["create_ticket"].parameters["properties"]) == {"project", "subject", "description"}
