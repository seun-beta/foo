import importlib.util
import sys
from pathlib import Path
from typing import Any

from foo_coworkers.settings import ROOT

spec = importlib.util.spec_from_file_location("register_mcp", Path(ROOT, "scripts", "register_mcp.py"))
assert spec and spec.loader
register_mcp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = register_mcp  # dataclasses look their module up there
spec.loader.exec_module(register_mcp)

OTHER = {"id": "abc", "name": "d19-stub", "enabled": True, "baseURL": "http://x/mcp", "tool_configs": []}


def config(servers: list[dict[str, Any]]) -> dict[str, Any]:
    return {"services": [{"id": "s"}], "mcp": {"enabled": True, "servers": servers}}


def test_adds_our_servers_and_keeps_others() -> None:
    out = register_mcp.with_our_servers(config([OTHER]), "sec", enabled=True)
    names = [server["name"] for server in out["mcp"]["servers"]]
    assert names == ["d19-stub", "foo-knowledge", "foo-redmine"]
    assert out["mcp"]["servers"][0] == OTHER
    assert out["services"] == [{"id": "s"}]
    knowledge = out["mcp"]["servers"][1]
    assert knowledge["id"] == ""  # the plugin mints new ids
    assert knowledge["headers"] == {"X-Foo-Mcp-Key": "sec"}
    assert knowledge["baseURL"] == "http://host.docker.internal:8790/knowledge/mcp"
    policies = {
        tool["name"]: tool["policy"]
        for server in out["mcp"]["servers"][1:]
        for tool in server["tool_configs"]
    }
    assert policies["search_knowledge"] == "auto_run_everywhere"
    assert policies["create_ticket"] == "ask"


def test_is_idempotent_and_keeps_ids() -> None:
    first = register_mcp.with_our_servers(config([OTHER]), "sec", enabled=True)
    for server in first["mcp"]["servers"]:
        server["id"] = server["id"] or "minted-" + server["name"]
    again = register_mcp.with_our_servers(first, "sec", enabled=False)
    assert [server["id"] for server in again["mcp"]["servers"]] == [
        "abc",
        "minted-foo-knowledge",
        "minted-foo-redmine",
    ]
    assert [server["enabled"] for server in again["mcp"]["servers"]] == [True, False, False]
