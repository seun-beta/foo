from typing import Any

from foo_coworkers.settings import get_settings
from foo_coworkers.setup.plugin import with_plugin_settings

OTHER = {"id": "x", "name": "Other", "type": "anthropic", "apiKey": "k"}


def config(services: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {"services": services, "mcp": {"enabled": False, "servers": None}, "defaultBotName": "b"}


def test_adds_the_service_on_a_fresh_plugin() -> None:
    settings = get_settings()
    out = with_plugin_settings(config(None), settings)
    [service] = out["services"]
    assert service["id"] == ""  # the plugin mints it
    assert service["name"] == settings.coworkers.service
    assert service["apiKey"] == settings.openai_api_key
    assert out["mcp"] == {"enabled": True, "servers": None}
    assert out["enableChannelMentionToolCalling"] is True
    assert out["telemetryOutput"] == "otlp"
    assert out["defaultBotName"] == "b"


def test_updates_ours_in_place_and_keeps_others() -> None:
    settings = get_settings()
    ours = {"id": "kept", "name": settings.coworkers.service, "apiKey": "old", "orgId": ""}
    out = with_plugin_settings(config([OTHER, ours]), settings)
    assert out["services"][0] == OTHER
    assert out["services"][1]["id"] == "kept"
    assert out["services"][1]["apiKey"] == settings.openai_api_key
    assert with_plugin_settings(out, settings) == out
