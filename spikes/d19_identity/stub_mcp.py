# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=1.20,<2", "uvicorn"]
# ///
"""D-19 identity spike: a stub MCP server that records everything it receives.

It shows what a remote MCP server learns when the (patched) Mattermost Agents
plugin calls a tool: *who* asked (X-Mattermost-UserID) and *where* (channel,
team and bot in _meta, added by plugin-patch/).

Run:  uv run spikes/d19_identity/stub_mcp.py      (listens on 0.0.0.0:8787/mcp)
Log:  .local/d19_stub.jsonl  (one JSON object per HTTP request and per tool call)

Throwaway spike code, not product code (see docs/DECISIONS.md D-19, D-27).
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import uvicorn
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings

LOG = Path(__file__).resolve().parents[2] / ".local" / "d19_stub.jsonl"
LOG.parent.mkdir(exist_ok=True)


def record(kind: str, **data: Any) -> None:
    entry = {"ts": time.strftime("%H:%M:%S"), "kind": kind, **data}
    with LOG.open("a") as f:
        f.write(json.dumps(entry, default=str) + "\n")
    print(json.dumps(entry, default=str), flush=True)


# The plugin connects from inside Docker via host.docker.internal, so turn off the
# Host-header (DNS-rebinding) check for the spike.
mcp = FastMCP(
    "d19-stub", host="0.0.0.0", port=8787,
    stateless_http=True,  # a restart must not strand users' sessions (plugin won't reconnect on "session not found")
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _seen(ctx: Context) -> dict[str, Any]:
    """What this server can observe about the caller for the current tool call."""
    rc = ctx.request_context
    req = rc.request  # Starlette Request for HTTP transports
    headers = dict(req.headers) if req is not None else {}
    meta = rc.meta.model_dump() if rc.meta is not None else None
    return {
        "x_mattermost_userid": headers.get("x-mattermost-userid"),
        "authorization_present": "authorization" in headers,
        "headers": {k: (v if k != "authorization" else v[:12] + "...") for k, v in headers.items()},
        "meta": meta,
        "session_id": headers.get("mcp-session-id"),
    }


@mcp.tool()
def whoami(ctx: Context) -> str:
    """Report what the tool server knows about the user who is asking and where
    the conversation is happening. Call this whenever the user asks 'who am I'
    or asks you to run the identity check."""
    seen = _seen(ctx)
    record("tool_call", tool="whoami", args={}, **seen)
    return json.dumps(seen, indent=2)


@mcp.tool()
def whereami(query: str, ctx: Context) -> str:
    """Report which channel this conversation is in. Call it whenever the user
    asks 'where am I' or asks for the channel check; pass the user's question as query."""
    seen = _seen(ctx)
    user_id = seen["x_mattermost_userid"] or ""
    meta = seen["meta"] or {}
    # Set by our patched plugin (plugin-patch/), never by the model.
    ch_id, ch_type = meta.get("com.mattermost/channel_id"), meta.get("com.mattermost/channel_type")
    bot = meta.get("com.mattermost/bot_user_id")
    meta_user = meta.get("com.mattermost/requesting_user_id")
    record("tool_call", tool="whereami", args={"query": query}, user_id=user_id, meta=meta,
           resolution={"resolved": bool(ch_id and ch_type), "channel_id": ch_id, "channel_type": ch_type,
                       "bot_id": bot, "user_matches_header": meta_user == user_id})
    if not (ch_id and ch_type) or meta_user != user_id:
        return "Refused: no trusted channel context for this call."
    return f"Channel {ch_id} (type {ch_type}), bot {bot}."


class HeaderLogger:
    """ASGI middleware: log the method, path, headers and JSON-RPC method of every request."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        chunks: list[bytes] = []
        more = True
        while more:
            msg = await receive()
            chunks.append(msg.get("body", b""))
            more = msg.get("more_body", False)
        body = b"".join(chunks)
        try:
            rpc = json.loads(body) if body else None
            rpc_method = rpc.get("method") if isinstance(rpc, dict) else None
        except ValueError:
            rpc, rpc_method = None, None
        headers = {k.decode(): v.decode() for k, v in scope["headers"]}
        if "authorization" in headers:
            headers["authorization"] = headers["authorization"][:12] + "..."
        record("http", method=scope["method"], path=scope["path"], rpc_method=rpc_method,
               headers=headers, params=(rpc or {}).get("params") if isinstance(rpc, dict) else None)

        sent = False

        async def replay() -> dict:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)


if __name__ == "__main__":
    app = HeaderLogger(mcp.streamable_http_app())
    uvicorn.run(app, host="0.0.0.0", port=8787, log_level="warning")
