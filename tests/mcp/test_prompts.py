from fastmcp import FastMCP

from foo_coworkers import prompts
from foo_coworkers.mcp import knowledge_server, redmine_server


async def descriptions(server: FastMCP) -> dict[str, str]:
    return {tool.name: tool.description or "" for tool in await server.list_tools()}


async def test_knowledge_server_reads_its_prompts() -> None:
    server = knowledge_server.build_server()
    assert server.instructions == prompts.text("mcp/knowledge/instructions")
    tools = await descriptions(server)
    assert set(tools) == {"search_knowledge", "find_conflicts", "get_document", "who_owns", "route_request"}
    assert tools == {name: prompts.text(f"mcp/knowledge/{name}") for name in tools}


async def test_injected_parameters_are_not_in_the_tool_schemas() -> None:
    tools = {tool.name: tool for tool in await knowledge_server.build_server().list_tools()}
    assert set(tools["search_knowledge"].parameters["properties"]) == {"query"}
    redmine = {tool.name: tool for tool in await redmine_server.build_server().list_tools()}
    assert set(redmine["create_ticket"].parameters["properties"]) == {"project", "subject", "description"}
