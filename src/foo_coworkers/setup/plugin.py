"""What the Agents plugin and Mattermost need before any coworker exists, idempotently: the
LLM service every coworker uses (``settings.coworkers.service``, key ``OPENAI_API_KEY``), MCP
and tool calls on channel mentions turned on, the plugin's traces sent to our OTel collector,
and Mattermost allowed to call our app by its Compose name."""

from __future__ import annotations

from typing import Any

from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.settings import Settings, get_settings
from foo_coworkers.setup.mcp import plugin_client, update_config


def with_plugin_settings(config: dict[str, Any], settings: Settings) -> dict[str, Any]:
    name = settings.coworkers.service
    services = config["services"] or []

    def ours(existing: dict[str, Any]) -> dict[str, Any]:
        return {
            **existing,
            "name": name,
            "type": "openai",
            "apiKey": settings.openai_api_key,
            "defaultModel": settings.coworkers.model,
            "useResponsesAPI": True,
        }

    updated = [ours(service) if service["name"] == name else service for service in services]
    if not any(service["name"] == name for service in services):
        updated.append(ours({"id": ""}))  # the plugin mints the id
    return {
        **config,
        "services": updated,
        "enableChannelMentionToolCalling": True,
        "mcp": {**config["mcp"], "enabled": True},
        "telemetryOutput": "otlp",
        "openTelemetryEndpoint": settings.tracing.plugin_otlp_endpoint,
    }


async def configure() -> None:
    settings = get_settings()
    mm = await Mattermost.login_admin(settings)
    try:
        internal = {"AllowedUntrustedInternalConnections": settings.app.public_host}
        await mm.api("PUT", "/config/patch", {"ServiceSettings": internal})
    finally:
        await mm.aclose()
    async with await plugin_client() as client:
        await update_config(client, lambda config: with_plugin_settings(config, settings))
    print(f"plugin: LLM service {settings.coworkers.service}, MCP on, traces to the collector")
