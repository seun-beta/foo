from pathlib import Path
from typing import Any

import pytest
import yaml

from foo_coworkers.contracts import Scope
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


def test_parse_builds_scope_and_strips_instructions() -> None:
    template = templates.parse(minimal(), "  be helpful  ")
    assert template.scope == Scope(sources=frozenset({"bookstack"}), spaces=frozenset({"it"}))
    assert template.instructions == "be helpful"
    assert template.tools == {"http://h:1/mcp": ("search_knowledge",)}
    assert template.schedule is None


def test_flagger_scope_includes_chat_so_runbook_disputes_count() -> None:
    # The "dc1 is gone" threads are what makes the sessions runbook a conflict (D-50).
    flagger = templates.load(TEMPLATES / "runbook-flagger.yaml")
    assert flagger.scope.sources == {"bookstack", "gitea", "mattermost"}
    assert flagger.scope.allows("mattermost", "team-eng-subscriptions")


def test_scope_round_trips() -> None:
    scope = templates.scope_from_dict(
        {"sources": ["gitea", "redmine"], "projects": ["it"], "repos": ["foo/a"]}
    )
    assert templates.scope_from_dict(templates.scope_to_dict(scope)) == scope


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


def test_file_name_must_match_name(tmp_path: Path) -> None:
    path = tmp_path / "other.yaml"
    path.write_text(yaml.safe_dump(minimal()))
    with pytest.raises(ValueError, match="file name"):
        templates.load(path)
