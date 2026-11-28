"""The foo-knowledge MCP server (D-16): search, conflicts, ownership and routing over the
knowledge layer, with every result checked by the guard (scope, denylist, audience).

    uv run python -m foo_coworkers.mcp.knowledge_server      # http://127.0.0.1:8790/mcp
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from foo_coworkers import security
from foo_coworkers.contracts import KnowledgeIndex, OwnerClaim, OwnershipGraph, SearchHit
from foo_coworkers.coworkers.registry import DbCoworkerRegistry
from foo_coworkers.db import connect
from foo_coworkers.knowledge import build
from foo_coworkers.knowledge.texts import TEXTS
from foo_coworkers.mcp.audit import AuditStore
from foo_coworkers.mcp.guard import Guard, RefusedError, audience_note
from foo_coworkers.mcp.mattermost import MattermostDirectory
from foo_coworkers.mcp.serve import serve
from foo_coworkers.prompts import MESSAGES, server_prompts
from foo_coworkers.settings import get_settings

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None


class KnowledgeTools:
    """The tools, independent of the MCP transport. Each returns JSON text for the model."""

    def __init__(
        self,
        guard: Guard,
        index: KnowledgeIndex,
        graph: OwnershipGraph,
        search_results: int,
        ask_when_unclear: str,
    ) -> None:
        self._guard = guard
        self._index = index
        self._graph = graph
        self._search_results = search_results
        self._ask_when_unclear = ask_when_unclear

    def search_knowledge(self, headers: Headers, meta: Meta, query: str) -> str:
        with self._guard.call("search_knowledge", headers, meta, {"query": query}) as call:
            hits = self._index.search(
                query, ctx=call.ctx, scope=call.coworker.scope, limit=self._search_results
            )
            shown, held_back = self._guard.visible(call, hits)
            call.doc_ids = [hit.doc_id for hit in shown]
            call.detail = f"shown={len(shown)} held_back={held_back}"
            return _dumps(
                {
                    "results": [_hit(hit) for hit in shown],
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
                            "sources": [_hit(hit) for hit in shown],
                            "held_back": held_back,
                        }
                    )
                    call.doc_ids += [hit.doc_id for hit in shown]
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
                raise RefusedError(MESSAGES.no_document.format(doc_id=doc_id)) from None
            shown, held_back = self._guard.visible(call, [doc])
            if not shown:
                if held_back:
                    raise RefusedError(audience_note(call.ctx, held_back))
                raise RefusedError(MESSAGES.no_document.format(doc_id=doc_id))
            call.doc_ids = [doc.doc_id]
            return _dumps(_hit(shown[0], text_key="text"))

    def who_owns(self, headers: Headers, meta: Meta, entity: str) -> str:
        with self._guard.call("who_owns", headers, meta, {"entity": entity}) as call:
            claims, held_back = self._guard.visible_claims(call, self._graph.who_owns(entity, ctx=call.ctx))
            call.detail = f"claims={len(claims)} held_back={held_back}"
            return _dumps(
                {
                    "entity": entity,
                    "claims": [_claim(claim) for claim in claims],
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
                    {
                        "entity": entity,
                        "route_to": None,
                        "note": note or MESSAGES.no_owner.format(entity=entity),
                    }
                )
            if claims[0].stale:  # current claims come first (D-49), so no team claim is current
                call.detail = f"ownership unclear held_back={held_back}"
                return _dumps(_unclear_route(entity, claims, self._ask_when_unclear, held_back, note))
            best = claims[0]
            call.detail = f"route_to={best.who} held_back={held_back}"
            return _dumps(
                {
                    "entity": entity,
                    "route_to": best.who,
                    "channel": best.channel,
                    "confidence": best.confidence,
                    "stale": best.stale,
                    "evidence": [item.url for item in best.evidence],
                    "other_claims": [claim.who for claim in claims[1:]],
                    "held_back": held_back,
                    "note": note,
                }
            )


def _unclear_route(
    entity: str, claims: list[OwnerClaim], ask_in: str, held_back: int, note: str
) -> dict[str, Any]:
    """No route: every team claim rests on stale evidence (a dissolved team, a stale
    catalog). The stale candidates with their evidence, and where to ask instead."""
    stale = [claim for claim in claims if claim.stale]
    unclear = TEXTS.ownership_unclear.format(
        entity=entity,
        candidates=TEXTS.ownership_unclear_joiner.join(claim.who for claim in stale),
        ask_in=ask_in,
    )
    return {
        "entity": entity,
        "route_to": None,
        "ownership": "unclear",
        "ask_in": ask_in,
        "stale_candidates": [_claim(claim) for claim in stale],
        "other_claims": [claim.who for claim in claims if not claim.stale],
        "held_back": held_back,
        "note": " ".join(part for part in (unclear, note) if part),
    }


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
                "kind": item.kind,
                "citation": item.url,
                "detail": item.detail,
                "visible_to": sorted(item.visibility),
                "stale": item.stale,
            }
            for item in claim.evidence
        ],
    }


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


PROMPTS = server_prompts("knowledge")


def build_server(tools: KnowledgeTools) -> MCPServer:
    """The MCP server; what the model reads about it comes from prompts/mcp/knowledge.yaml."""
    server = MCPServer("foo-knowledge", instructions=PROMPTS.instructions)

    @server.tool(description=PROMPTS.tools["search_knowledge"])
    def search_knowledge(query: str, ctx: Context) -> str:
        return tools.search_knowledge(ctx.headers, ctx.request_context.meta, query)

    @server.tool(description=PROMPTS.tools["find_conflicts"])
    def find_conflicts(topic: str, ctx: Context) -> str:
        return tools.find_conflicts(ctx.headers, ctx.request_context.meta, topic)

    @server.tool(description=PROMPTS.tools["get_document"])
    def get_document(doc_id: str, ctx: Context) -> str:
        return tools.get_document(ctx.headers, ctx.request_context.meta, doc_id)

    @server.tool(description=PROMPTS.tools["who_owns"])
    def who_owns(entity: str, ctx: Context) -> str:
        return tools.who_owns(ctx.headers, ctx.request_context.meta, entity)

    @server.tool(description=PROMPTS.tools["route_request"])
    def route_request(entity: str, ctx: Context) -> str:
        return tools.route_request(ctx.headers, ctx.request_context.meta, entity)

    return server


def main() -> None:
    settings = get_settings()
    knowledge = build(settings)
    guard = Guard(
        secret=settings.mcp_shared_secret,
        registry=DbCoworkerRegistry(knowledge.conn),
        access=knowledge.access,
        denylist=settings.denylist,
        directory=MattermostDirectory(
            settings.mm_url,
            settings.mm_admin_user,
            settings.mm_admin_password,
            settings.mcp.directory_timeout,
        ),
        audit=AuditStore(connect),
        security=security.build(settings),
    )
    tools = KnowledgeTools(
        guard,
        knowledge.index,
        knowledge.graph,
        settings.knowledge.search_results,
        settings.ownership.ask_when_unclear,
    )
    serve(build_server(tools), settings.mcp.knowledge_port, settings.mcp)


if __name__ == "__main__":
    main()
