"""Search Hub sub-graph for hybrid retrieval and reranking."""

import hashlib
import logging
from typing import Any, Dict, List

from langgraph.graph import END, StateGraph

from ...utils.vector_store import memory

logger = logging.getLogger(__name__)


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="ignore")).hexdigest()[:12]


class SearchState(Dict):
    query: str
    context: str
    reranked_docs: List[Dict[str, Any]]


async def retrieve_docs(state: SearchState):
    query = state["query"]
    logger.info("Sub-graph [Search]: retrieving query_hash=%s", _fingerprint(query))
    results = await memory.search(query, k=5)
    return {"reranked_docs": results}


async def rerank_results(state: SearchState):
    docs = state["reranked_docs"]
    logger.info("Sub-graph [Search]: reranking documents count=%s", len(docs))
    final_context = "\n\n".join([f"[Source: {d['source']}]\n{d['content']}" for d in docs[:3]])
    return {"context": final_context}


def build_search_graph():
    builder = StateGraph(SearchState)
    builder.add_node("retrieve", retrieve_docs)
    builder.add_node("rerank", rerank_results)
    builder.set_entry_point("retrieve")
    builder.add_edge("retrieve", "rerank")
    builder.add_edge("rerank", END)
    return builder.compile()


search_hub = build_search_graph()
