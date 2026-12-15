"""On-demand hybrid retrieval with explicit evidence status."""

from ..knowledge.models import KnowledgeQuery
from ..tools.spec import ToolSpec


def build_search_rental_knowledge_tool(retriever):
    async def search(args, _):
        outcome = await retriever.search(KnowledgeQuery(args["query"], args.get("top_k", 5)))
        return {"knowledge_status": outcome.status, "results": [hit.to_dict() for hit in outcome.hits],
                "legal_conclusion": False, "source_trust": "reference_data"}

    return ToolSpec(name="search_rental_knowledge", handler=search, side_effect="read",
                    description="Find source-bearing snippets in the curated housing knowledge corpus.",
                    input_schema={"type": "object", "required": ["query"], "additionalProperties": False,
                                  "properties": {"query": {"type": "string"}, "top_k": {"type": "integer", "minimum": 1, "maximum": 10}}})
