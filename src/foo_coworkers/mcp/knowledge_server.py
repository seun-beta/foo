"""The foo-knowledge MCP server (D-16): search, conflicts, ownership and routing over the
knowledge layer, with every result checked by the guard (scope, denylist, audience).

    uv run python -m foo_coworkers.mcp.knowledge_server      # http://127.0.0.1:8790/mcp
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from foo_coworkers.contracts import KnowledgeIndex, OwnerClaim, OwnershipGraph, SearchHit
from foo_coworkers.db import connect
from foo_coworkers.mcp.audit import AuditStore
from foo_coworkers.mcp.denylist import DEFAULT_DENYLIST
from foo_coworkers.mcp.fakes import DEV_REGISTRY, demo_knowledge, load_registry
from foo_coworkers.mcp.guard import Guard, Refused, audience_note
from foo_coworkers.mcp.mattermost import MattermostDirectory
from foo_coworkers.mcp.serve import serve
from foo_coworkers.settings import get_settings

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None


class KnowledgeTools:
    """The tools, independent of the MCP transport. Each returns JSON text for the model."""

    def __init__(self, guard: Guard, index: KnowledgeIndex, graph: OwnershipGraph) -> None:
        self._guard = guard
        self._index = index
        self._graph = graph

    def search_knowledge(self, headers: Headers, meta: Meta, query: str) -> str:
        with self._guard.call("search_knowledge", headers, meta, {"query": query}) as call:
            hits = self._index.search(query, ctx=call.ctx, scope=call.coworker.scope)
            shown, held_back = self._guard.visible(call, hits)
            call.doc_ids = [h.doc_id for h in shown]
            call.detail = f"shown={len(shown)} held_back={held_back}"
            return _dumps(
                {
                    "results": [_hit(h) for h in shown],
                    "held_back": held_back,
                    "note": audience_note(call.ctx, held_back),
                }
            )

    def find_conflicts(self, headers: Headers, meta: Meta, topic: str) -> str:
        with self._guard.call("find_conflicts", headers, meta, {"topic": topic}) as call:
            conflicts = []
            total_held_back = 0
            for conflict in self._index.conflicts(topic, ctx=call.ctx, scope=call.coworker.scope):
                shown, held_back = self._guard.visible(call, list(conflict.hits))
                total_held_back += held_back
                if shown:
                    conflicts.append(
                        {
                            "topic": conflict.topic,
                            "summary": conflict.summary,
                            "sources": [_hit(h) for h in shown],
                            "held_back": held_back,
                        }
                    )
                    call.doc_ids += [h.doc_id for h in shown]
            call.detail = f"conflicts={len(conflicts)} held_back={total_held_back}"
            return _dumps(
                {
                    "conflicts": conflicts,
                    "held_back": total_held_back,
                    "note": audience_note(call.ctx, total_held_back),
                }
            )

    def get_document(self, headers: Headers, meta: Meta, doc_id: str) -> str:
        with self._guard.call("get_document", headers, meta, {"doc_id": doc_id}) as call:
            try:
                doc = self._index.get_document(doc_id, ctx=call.ctx, scope=call.coworker.scope)
            except KeyError:
                raise Refused(f"No document {doc_id!r} is available to you here.") from None
            shown, held_back = self._guard.visible(call, [doc])
            if not shown:
                if held_back:
                    raise Refused(audience_note(call.ctx, held_back))
                raise Refused(f"No document {doc_id!r} is available to you here.")
            call.doc_ids = [doc.doc_id]
            return _dumps(_hit(doc, text_key="text"))

    def who_owns(self, headers: Headers, meta: Meta, entity: str) -> str:
        with self._guard.call("who_owns", headers, meta, {"entity": entity}) as call:
            claims, held_back = self._guard.visible_claims(call, self._graph.who_owns(entity, ctx=call.ctx))
            call.detail = f"claims={len(claims)} held_back={held_back}"
            return _dumps(
                {
                    "entity": entity,
                    "claims": [_claim(c) for c in claims],
                    "disputed": len(claims) > 1,
                    "held_back": held_back,
                    "note": audience_note(call.ctx, held_back),
                }
            )

    def route_request(self, headers: Headers, meta: Meta, entity: str) -> str:
        with self._guard.call("route_request", headers, meta, {"entity": entity}) as call:
            claims, held_back = self._guard.visible_claims(call, self._graph.who_owns(entity, ctx=call.ctx))
            note = audience_note(call.ctx, held_back)
            if not claims:
                call.detail = f"no owner held_back={held_back}"
                return _dumps(
                    {"entity": entity, "route_to": None, "note": note or f"No owner is known for {entity!r}."}
                )
            best = claims[0]
            call.detail = f"route_to={best.who} held_back={held_back}"
            return _dumps(
                {
                    "entity": entity,
                    "route_to": best.who,
                    "channel": best.channel,
                    "confidence": best.confidence,
                    "stale": best.stale,
                    "evidence": [e.url for e in best.evidence],
                    "other_claims": [c.who for c in claims[1:]],
                    "held_back": held_back,
                    "note": note,
                }
            )


def _hit(hit: SearchHit, text_key: str = "snippet") -> dict[str, Any]:
    return {
        "doc_id": hit.doc_id,
        "title": hit.title,
        "citation": hit.url,
        "source": hit.source,
        "container": hit.container,
        "updated_at": hit.updated_at.isoformat(),
        "owner": hit.owner,
        "visible_to": sorted(hit.visibility),
        "stale": hit.stale,
        "stale_reason": hit.stale_reason,
        "conflicts_with": list(hit.conflicts_with),
        text_key: hit.snippet,
    }


def _claim(claim: OwnerClaim) -> dict[str, Any]:
    return {
        "who": claim.who,
        "channel": claim.channel,
        "confidence": claim.confidence,
        "stale": claim.stale,
        "evidence": [
            {
                "kind": e.kind,
                "citation": e.url,
                "detail": e.detail,
                "visible_to": sorted(e.visibility),
                "stale": e.stale,
            }
            for e in claim.evidence
        ],
    }


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


INSTRUCTIONS = (
    "Foo Corp's company knowledge: wiki, tickets, code and chat. Cite every fact with the "
    "result's citation URL. When sources conflict or are stale, show both sides; never pick "
    "one silently."
)


def build_server(tools: KnowledgeTools) -> MCPServer:
    server = MCPServer("foo-knowledge", instructions=INSTRUCTIONS)

    @server.tool()
    def search_knowledge(query: str, ctx: Context) -> str:
        """Search Foo Corp's wiki, tickets, code and chat. Returns results with a citation
        URL, last update, owner, who can see each one, and stale or conflict flags."""
        return tools.search_knowledge(ctx.headers, ctx.request_context.meta, query)

    @server.tool()
    def find_conflicts(topic: str, ctx: Context) -> str:
        """Find sources that disagree about a topic (for example an old policy and a newer
        one). Show the user every side with its citation and date."""
        return tools.find_conflicts(ctx.headers, ctx.request_context.meta, topic)

    @server.tool()
    def get_document(doc_id: str, ctx: Context) -> str:
        """Read the full text of one result from search_knowledge, by its doc_id."""
        return tools.get_document(ctx.headers, ctx.request_context.meta, doc_id)

    @server.tool()
    def who_owns(entity: str, ctx: Context) -> str:
        """Who owns a service, repo or area, with the evidence for each claim. Several
        claims mean the evidence disagrees: say so."""
        return tools.who_owns(ctx.headers, ctx.request_context.meta, entity)

    @server.tool()
    def route_request(entity: str, ctx: Context) -> str:
        """Where to send a request about a service, repo or area: the owning team and its
        Mattermost channel."""
        return tools.route_request(ctx.headers, ctx.request_context.meta, entity)

    return server


def main() -> None:
    settings = get_settings()
    # Dev wiring until WS-1 and WS-3 merge: the lead swaps in the real index, graph,
    # access checker and coworker registry here.
    access, index, graph = demo_knowledge()
    guard = Guard(
        secret=settings.mcp_shared_secret,
        registry=load_registry(DEV_REGISTRY),
        access=access,
        denylist=DEFAULT_DENYLIST,
        directory=MattermostDirectory(settings.mm_url, settings.mm_admin_user, settings.mm_admin_password),
        audit=AuditStore(connect),
    )
    serve(build_server(KnowledgeTools(guard, index, graph)), settings.mcp_knowledge_port)


if __name__ == "__main__":
    main()
