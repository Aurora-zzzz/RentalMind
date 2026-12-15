"""Explicit episodic recall within the current authenticated scope."""

import asyncio

from ..memory.models import EpisodicScope, MemoryQuery, MemoryQueryPlan
from .rental import _tool


def build_recall_tool(store, timeout):
    async def recall(args, ctx):
        query, limit = args["query"].strip(), args.get("top_k", 5)
        if not query or not 1 <= limit <= 10:
            raise ValueError("Supply a query and top_k in 1..10")
        requested = args.get("scope", "user")
        scope = "session" if ctx.user_id == "anonymous" else requested
        if store is None:
            return {"status": "disabled", "scope": scope, "events": []}
        plan = MemoryQueryPlan(ctx.user_id, ctx.session_id, episodic_scope=EpisodicScope(scope),
                               max_episodic_items=limit)
        try:
            memories = await asyncio.wait_for(store.query(plan, MemoryQuery(ctx.user_id, ctx.session_id, query)),
                                              timeout)
        except Exception:
            return {"status": "unavailable", "scope": scope, "events": []}
        return {"status": "ok" if memories else "no_match", "scope": scope,
                "scope_limited": scope != requested, "events": [event.to_dict() for event in memories]}

    return _tool("recall_memory", ("Recall episodic events, such as past decisions and their reasons. "
                                   "Read active long-term preferences from the profile in context."), recall,
                 {"query": {"type": "string"}, "top_k": {"type": "integer", "minimum": 1, "maximum": 10},
                  "scope": {"type": "string", "enum": ["session", "user"]}}, ("query",))
