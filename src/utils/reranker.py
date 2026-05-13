"""Semantic reranker service."""

import hashlib
import logging
import os
from typing import Any, Dict, List, Optional

from src.utils.config import get_settings
from src.infrastructure.azure_openai_factory import create_chat_model, azure_openai_auth_plan
from src.utils.langchain_compat import AzureChatOpenAI, HumanMessage, LANGCHAIN_AVAILABLE

logger = logging.getLogger(__name__)


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="ignore")).hexdigest()[:12]


class GerepReranker:
    """LLM-backed reranker with safe logging and deterministic fallback scoring."""

    def __init__(self, mode: str = "azure", api_version: str = "2024-02-01"):
        self.mode = mode
        self.api_version = api_version
        self._client: Optional[AzureChatOpenAI] = None
        self.logger = logger

    @property
    def client(self) -> AzureChatOpenAI:
        """Lazy initialization of reranking client."""
        if self._client is None:
            self._client = create_chat_model(
                deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o"),
                temperature=0.1,
            )
        return self._client

    async def rerank(self, query: str, documents: List[Dict[str, Any]], top_n: int = 3) -> List[Dict[str, Any]]:
        """Rerank documents using LLM-based cross-encoder scoring."""
        self.logger.info("Reranking documents count=%s query_hash=%s", len(documents), _fingerprint(query))

        if not documents:
            return []
        if len(documents) == 1:
            documents[0]["rerank_score"] = 1.0
            return documents[:top_n]

        scored_docs = []
        for doc in documents:
            content = doc.get("content", doc.get("page_content", ""))
            source = doc.get("source", doc.get("metadata", {}).get("source", "unknown"))
            if not LANGCHAIN_AVAILABLE or not azure_openai_auth_plan().ready:
                score = self._fallback_score(query, content)
            else:
                try:
                    score = await self._score_relevance(query, content)
                except Exception:
                    self.logger.warning("Reranking scoring failed source=%s; using fallback", source)
                    score = self._fallback_score(query, content)

            scored_docs.append({
                "content": content,
                "source": source,
                "metadata": doc.get("metadata", {}),
                "rerank_score": score,
            })

        ranked_docs = sorted(scored_docs, key=lambda x: x.get("rerank_score", 0), reverse=True)
        self.logger.info(
            "Reranked top document source=%s score=%.2f",
            ranked_docs[0].get("source"),
            ranked_docs[0].get("rerank_score", 0),
        )
        return ranked_docs[:top_n]

    async def _score_relevance(self, query: str, document_content: str) -> float:
        """Score document relevance using an LLM scorer prompt."""
        scoring_prompt = f"""You are a relevance scorer for an insurance assistant.
Rate how relevant the document is to answering the user's question.

Question: {query}

Document:
{document_content[:2000]}

Respond with ONLY a number between 0.0 and 1.0.
0.0 = Not relevant at all
1.0 = Highly relevant, directly answers the question

Score:"""
        response = await self.client.ainvoke([HumanMessage(content=scoring_prompt)])
        try:
            score = float(response.content.strip())
            return max(0.0, min(1.0, score))
        except (ValueError, AttributeError):
            return self._fallback_score(query, document_content)

    def _fallback_score(self, query: str, document_content: str) -> float:
        """Fallback scoring using keyword overlap."""
        query_terms = set(query.lower().split())
        doc_terms = set(document_content.lower().split())
        if not doc_terms:
            return 0.0
        overlap = len(query_terms & doc_terms)
        score = overlap / max(len(query_terms), 1)
        insurance_terms = {"remboursement", "garantie", "cotisation", "sinistre", "prestation", "contrat", "assuré"}
        insurance_boost = len(insurance_terms & doc_terms) * 0.1
        return min(1.0, score + insurance_boost)

    async def batch_rerank(self, query: str, document_batches: List[List[Dict[str, Any]]], top_n: int = 3) -> List[Dict[str, Any]]:
        """Rerank multiple batches of documents and merge results."""
        all_docs = []
        for batch in document_batches:
            batch_with_scores = await self.rerank(query, batch, top_n=len(batch))
            all_docs.extend(batch_with_scores)
        return await self.rerank(query, all_docs, top_n=top_n)


def get_reranker() -> GerepReranker:
    """Lazy initialization singleton."""
    if not hasattr(get_reranker, "_instance"):
        get_reranker._instance = GerepReranker()
    return get_reranker._instance


reranker = get_reranker()
