"""The foo-knowledge MCP server (D-16): search, conflicts, ownership and routing over the
knowledge layer, with every result checked by the guard (scope, denylist, audience), and
``find_coworker``: which other coworker fits a request (D-77).
Mounted in the app at ``/knowledge/mcp`` (``app.py``).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from fastmcp import Context, FastMCP
from fastmcp.dependencies import CurrentHeaders, Depends

from foo_coworkers import messages, prompts
from foo_coworkers.contracts import CoworkerRegistry, KnowledgeIndex, OwnerClaim, OwnershipGraph, SearchHit
from foo_coworkers.knowledge import Knowledge, texts
from foo_coworkers.mcp import deps
from foo_coworkers.mcp.guard import Guard, RefusedError, audience_note
from foo_coworkers.services import Services

Headers = Mapping[str, str] | None
Meta = Mapping[str, Any] | None


class KnowledgeTools:
    def __init__(
        self,
        guard: Guard,
        index: KnowledgeIndex,
        graph: OwnershipGraph,
        registry: CoworkerRegistry,
        search_results: int,
        ask_when_unclear: str,
    ) -> None:
        self._guard = guard
        self._index = index
        self._graph = graph
        self._registry = registry
        self._search_results = search_results
        self._ask_when_unclear = ask_when_unclear

    async def search_knowledge(self, headers: Headers, meta: Meta, query: str) -> str:
        async with self._guard.call("search_knowledge", headers, meta, {"query": query}) as call:
            hits = await self._index.search(
                query, ctx=call.ctx, scope=call.coworker.scope, limit=self._search_results
            )
            shown, held_back = await self._guard.visible(call, hits)
            call.doc_ids = [hit.doc_id for hit in shown]
            call.detail = f"shown={len(shown)} held_back={held_back}"
            return call.reply(
                _dumps(
                    {
                        "results": [_hit(hit) for hit in shown],
                        "held_back": held_back,
                        "note": audience_note(call.ctx, held_back),
                    }
                )
            )

    async def find_conflicts(self, headers: Headers, meta: Meta, topic: str) -> str:
        async with self._guard.call("find_conflicts", headers, meta, {"topic": topic}) as call:
            conflicts = []
            total_held_back = 0
            for conflict in await self._index.conflicts(topic, ctx=call.ctx, scope=call.coworker.scope):
                shown, held_back = await self._guard.visible(call, list(conflict.hits))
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
            return call.reply(
                _dumps(
                    {
                        "conflicts": conflicts,
                        "held_back": total_held_back,
                        "note": audience_note(call.ctx, total_held_back),
                    }
                )
            )

    async def get_document(self, headers: Headers, meta: Meta, doc_id: str) -> str:
        async with self._guard.call("get_document", headers, meta, {"doc_id": doc_id}) as call:
            try:
                doc = await self._index.get_document(doc_id, ctx=call.ctx, scope=call.coworker.scope)
            except KeyError:
                raise RefusedError(messages.NO_DOCUMENT.format(doc_id=doc_id)) from None
            shown, held_back = await self._guard.visible(call, [doc])
            if not shown:
                if held_back:
                    raise RefusedError(audience_note(call.ctx, held_back))
                raise RefusedError(messages.NO_DOCUMENT.format(doc_id=doc_id))
            call.doc_ids = [doc.doc_id]
            return call.reply(_dumps(_hit(shown[0], text_key="text")))

    async def who_owns(self, headers: Headers, meta: Meta, entity: str) -> str:
        async with self._guard.call("who_owns", headers, meta, {"entity": entity}) as call:
            owners = await self._graph.who_owns(entity, ctx=call.ctx)
            claims, held_back = await self._guard.visible_claims(call, owners)
            call.detail = f"claims={len(claims)} held_back={held_back}"
            return call.reply(
                _dumps(
                    {
                        "entity": entity,
                        "claims": [_claim(claim) for claim in claims],
                        "disputed": len(claims) > 1,
                        "held_back": held_back,
                        "note": audience_note(call.ctx, held_back),
                    }
                )
            )

    async def route_request(self, headers: Headers, meta: Meta, entity: str) -> str:
        async with self._guard.call("route_request", headers, meta, {"entity": entity}) as call:
            owners = await self._graph.who_owns(entity, ctx=call.ctx)
            claims, held_back = await self._guard.visible_claims(call, owners)
            note = audience_note(call.ctx, held_back)
            if not claims:
                call.detail = f"no owner held_back={held_back}"
                return call.reply(
                    _dumps(
                        {
                            "entity": entity,
                            "route_to": None,
                            "note": note or messages.NO_OWNER.format(entity=entity),
                        }
                    )
                )
            if claims[0].stale:  # current claims come first (D-49), so no team claim is current
                call.detail = f"ownership unclear held_back={held_back}"
                return call.reply(
                    _dumps(_unclear_route(entity, claims, self._ask_when_unclear, held_back, note))
                )
            best = claims[0]
            call.detail = f"route_to={best.who} held_back={held_back}"
            return call.reply(
                _dumps(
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
            )

    async def find_coworker(self, headers: Headers, meta: Meta) -> str:
        async with self._guard.call("find_coworker", headers, meta, {}) as call:
            others = [
                coworker
                for coworker in await self._registry.all()
                if coworker.name != call.coworker.name and not coworker.paused
            ]
            call.detail = f"{len(others)} coworkers"
            if not others:
                return call.reply(messages.NO_COWORKERS)
            return call.reply(
                "\n".join(
                    messages.COWORKER_ROW.format(
                        name=other.name,
                        display_name=other.display_name,
                        routing=other.routing,
                        where=other.where,
                    )
                    for other in others
                )
            )


def _unclear_route(
    entity: str, claims: list[OwnerClaim], ask_in: str, held_back: int, note: str
) -> dict[str, Any]:
    """No route: every team claim rests on stale evidence (a dissolved team, a stale
    catalog). The stale candidates with their evidence, and where to ask instead."""
    stale = [claim for claim in claims if claim.stale]
    unclear = texts.OWNERSHIP_UNCLEAR.format(
        entity=entity,
        candidates=texts.OWNERSHIP_UNCLEAR_JOINER.join(claim.who for claim in stale),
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
        "link": f"[{hit.title}]({hit.url})",  # how to cite it in a reply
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


def knowledge_tools(
    services: Services = Depends(deps.services),
    knowledge: Knowledge = Depends(deps.knowledge),
    guard: Guard = Depends(deps.guard),
) -> KnowledgeTools:
    settings = services.settings
    return KnowledgeTools(
        guard,
        knowledge.index,
        knowledge.graph,
        services.registry(),
        settings.knowledge.search_results,
        settings.ownership.ask_when_unclear,
    )


def build_server() -> FastMCP:
    server = FastMCP("foo-knowledge", instructions=prompts.text("mcp/knowledge/instructions"))

    @server.tool(description=prompts.text("mcp/knowledge/search_knowledge"))
    async def search_knowledge(
        query: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: KnowledgeTools = Depends(knowledge_tools),
    ) -> str:
        return await tools.search_knowledge(headers, deps.tool_meta(ctx), query)

    @server.tool(description=prompts.text("mcp/knowledge/find_conflicts"))
    async def find_conflicts(
        topic: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: KnowledgeTools = Depends(knowledge_tools),
    ) -> str:
        return await tools.find_conflicts(headers, deps.tool_meta(ctx), topic)

    @server.tool(description=prompts.text("mcp/knowledge/get_document"))
    async def get_document(
        doc_id: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: KnowledgeTools = Depends(knowledge_tools),
    ) -> str:
        return await tools.get_document(headers, deps.tool_meta(ctx), doc_id)

    @server.tool(description=prompts.text("mcp/knowledge/who_owns"))
    async def who_owns(
        entity: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: KnowledgeTools = Depends(knowledge_tools),
    ) -> str:
        return await tools.who_owns(headers, deps.tool_meta(ctx), entity)

    @server.tool(description=prompts.text("mcp/knowledge/route_request"))
    async def route_request(
        entity: str,
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: KnowledgeTools = Depends(knowledge_tools),
    ) -> str:
        return await tools.route_request(headers, deps.tool_meta(ctx), entity)

    @server.tool(description=prompts.text("mcp/knowledge/find_coworker"))
    async def find_coworker(
        ctx: Context,
        headers: dict[str, str] = CurrentHeaders(),
        tools: KnowledgeTools = Depends(knowledge_tools),
    ) -> str:
        return await tools.find_coworker(headers, deps.tool_meta(ctx))

    return server
