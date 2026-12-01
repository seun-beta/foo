from typing import Any
from urllib.parse import urlparse

import pytest

from foo_coworkers.coworkers import templates
from foo_coworkers.settings import get_settings
from foo_coworkers.setup.mcp import SERVERS

TEMPLATES = get_settings().coworkers.templates_dir


def minimal(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": "x",
        "display_name": "X",
        "owner": "lee.kowalski",
        "max_tool_turns": 3,
        "instructions_prompt": "coworkers/assistant",
        "routing": "Questions about x.",
        "channels": {"access": "all"},
        "users": {"access": "all"},
        "tools": {"http://h:1/mcp": ["search_knowledge"]},
        "scope": {"sources": ["bookstack"], "spaces": ["it"]},
    }
    data.update(overrides)
    return data


def test_the_starter_templates_load() -> None:
    loaded = {template.name: template for template in templates.load_all(TEMPLATES)}
    assert set(loaded) == {
        "assistant",
        "devops",
        "it-helpdesk",
        "incident-coordinator",
        "support-escalation",
        "pr-helper",
        "service-desk",
        "team-assistant",
        "blank",
    }
    assert {name for name, template in loaded.items() if template.base_only} == {
        "service-desk",
        "team-assistant",
        "blank",
    }
    assert loaded["it-helpdesk"].channels == templates.AccessRule("allow", ("help-it",))
    for template in loaded.values():
        assert template.instructions and template.owner and template.tools and template.routing


def test_every_granted_tool_is_registered_on_its_server() -> None:
    by_path = {server.path: server for server in SERVERS.values()}
    for template in templates.load_all(TEMPLATES):
        for url, tools in template.tools.items():
            assert set(tools) <= set(by_path[urlparse(url).path].tools), (template.name, url)


def test_restricted_channels_are_blocked_for_coworkers_usable_anywhere() -> None:
    for name in ("assistant", "service-desk", "team-assistant", "blank"):
        template = templates.load(TEMPLATES / f"{name}.yaml")
        assert template.channels.access == "block"
        assert {"payroll", "hr-cases", "security-private", "exec-private", "team-exec-*"} <= set(
            template.channels.names
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"scope": {"sources": ["confluence"]}},
        {"channels": {"access": "allow"}},  # allow without names
        {"users": {"access": "everyone"}},
    ],
)
def test_invalid_templates_are_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        templates.parse(minimal(**overrides), "be helpful")


def test_the_model_comes_from_settings_unless_the_template_names_one() -> None:
    coworkers = get_settings().coworkers
    default = templates.parse(minimal(), "be helpful")
    assert (default.service, default.model) == (coworkers.service, coworkers.model)
    assert templates.parse(minimal(model="gpt-5.4-mini"), "be helpful").model == "gpt-5.4-mini"
