from typing import Any

import pytest

from foo_coworkers.coworkers import templates
from foo_coworkers.settings import get_settings

TEMPLATES = get_settings().coworkers.templates_dir


def minimal(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": "x",
        "display_name": "X",
        "owner": "lee.kowalski",
        "service": "OpenAI",
        "model": "gpt-5.4-nano",
        "max_tool_turns": 3,
        "instructions_prompt": "coworkers/who-owns",
        "channels": {"access": "all"},
        "users": {"access": "all"},
        "tools": {"http://h:1/mcp": ["search_knowledge"]},
        "scope": {"sources": ["bookstack"], "spaces": ["it"]},
    }
    data.update(overrides)
    return data


def test_the_four_d28_templates_load() -> None:
    loaded = {template.name: template for template in templates.load_all(TEMPLATES)}
    assert set(loaded) == {"policy-helper", "who-owns", "it-helpdesk", "runbook-flagger"}
    assert [name for name, template in loaded.items() if template.schedule] == ["runbook-flagger"]
    assert loaded["it-helpdesk"].channels == templates.AccessRule("allow", ("help-it",))
    for template in loaded.values():
        assert template.instructions and template.owner and template.tools


def test_restricted_channels_are_blocked_for_open_coworkers() -> None:
    for name in ("policy-helper", "who-owns"):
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
