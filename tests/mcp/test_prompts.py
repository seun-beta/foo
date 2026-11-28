"""What the model reads about our MCP servers comes from prompts/mcp/*.yaml."""

import asyncio

from mcp.server.mcpserver import MCPServer

from foo_coworkers.mcp import knowledge_server, redmine_server
from foo_coworkers.mcp.fakes import FakeGraph
from foo_coworkers.prompts import server_prompts
from foo_coworkers.settings import get_settings
from tests.mcp.conftest import Env
from tests.mcp.test_knowledge_server import FixedIndex
from tests.mcp.test_redmine_server import FakeRedmine


def descriptions(server: MCPServer) -> dict[str, str]:
    return {tool.name: tool.description or "" for tool in asyncio.run(server.list_tools())}


def test_knowledge_server_reads_its_prompts(env: Env) -> None:
    tools = knowledge_server.KnowledgeTools(
        env.guard, FixedIndex([]), FakeGraph({}), search_results=8, ask_when_unclear="eng-all"
    )
    server = knowledge_server.build_server(tools)
    assert server.instructions == server_prompts("knowledge").instructions
    assert descriptions(server) == server_prompts("knowledge").tools


def test_redmine_server_reads_its_prompts(env: Env) -> None:
    tools = redmine_server.RedmineTools(env.guard, get_settings().denylist, FakeRedmine(), env.audit)
    server = redmine_server.build_server(tools)
    assert server.instructions == server_prompts("redmine").instructions
    assert descriptions(server) == server_prompts("redmine").tools
