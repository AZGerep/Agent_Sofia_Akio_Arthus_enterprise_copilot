"""Gerep Vector Store Module.

Provides a strict interface for storing/retrieving knowledge from contracts.
Production must use a configured Azure AI Search backend; local FAISS is only a
non-production fallback for development and tests.
"""
from __future__ import annotations

import hashlib
import logging
import os
from typing import Any

try:
    from langchain.retrievers import ParentDocumentRetriever
    from langchain.storage import InMemoryStore
    from langchain_community.vectorstores import AzureSearch, FAISS
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except Exception:  # pragma: no cover - optional in lightweight audit envs
    ParentDocumentRetriever = None  # type: ignore
    InMemoryStore = None  # type: ignore
    AzureSearch = None  # type: ignore
    FAISS = None  # type: ignore
    RecursiveCharacterTextSplitter = None  # type: ignore

from src.utils.langchain_compat import AzureOpenAIEmbeddings

from src.utils.config import get_settings
from src.infrastructure.azure_openai_factory import create_embedding_model

logger = logging.getLogger(__name__)


class GerepVectorStore:
    """Cognitive knowledge base for Sofia."""

    def __init__(self, use_azure: bool | None = None):
        self._initialized = False
        self.logger = logging.getLogger(self.__class__.__name__)
        self.settings = get_settings()
        vector_store_type = os.getenv("VECTOR_STORE_TYPE", "AZURE" if self.settings.is_production else "FAISS").upper()
        self.use_azure = (use_azure if use_azure is not None else vector_store_type == "AZURE")
        self._embeddings = None
        self.store = None
        self.child_splitter = None
        self.parent_splitter = None
        self.vectorstore = None
        self.retriever = None

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        if ParentDocumentRetriever is None or InMemoryStore is None or RecursiveCharacterTextSplitter is None:
            raise RuntimeError("LangChain vector-store dependencies are not installed")
        self._embeddings = create_embedding_model()
        self.store = InMemoryStore()
        self.child_splitter = RecursiveCharacterTextSplitter(chunk_size=400, chunk_overlap=50)
        self.parent_splitter = RecursiveCharacterTextSplitter(chunk_size=2000, chunk_overlap=200)
        self._initialize_backend()
        self._initialized = True

    @property
    def embeddings(self):
        self._ensure_initialized()
        return self._embeddings

    def _initialize_backend(self) -> None:
        if self.use_azure:
            endpoint = os.getenv("AZURE_SEARCH_ENDPOINT")
            key = os.getenv("AZURE_SEARCH_API_KEY")
            index_name = os.getenv("AZURE_SEARCH_INDEX_NAME", "sofia-knowledge")
            if not endpoint or not key:
                if self.settings.is_production:
                    raise RuntimeError("Azure AI Search is required for production RAG")
                self.logger.warning("Azure AI Search not configured; falling back to local FAISS for non-production")
                self.use_azure = False
            else:
                self.logger.info("Initializing Azure AI Search vector store index=%s", index_name)
                if AzureSearch is None:
                    raise RuntimeError("langchain-community AzureSearch backend is not installed")
                self.vectorstore = AzureSearch(
                    azure_search_endpoint=endpoint,
                    azure_search_key=key,
                    index_name=index_name,
                    embedding_function=self._embeddings.embed_query,
                )

        if not self.use_azure:
            if self.settings.is_production:
                raise RuntimeError("Local FAISS vector store is forbidden in production")
            self.logger.info("Initializing local FAISS vector store for non-production")
            if FAISS is None:
                raise RuntimeError("FAISS backend is not installed")
            self.vectorstore = FAISS.from_texts(["Initial knowledge base"], self._embeddings)

        self.retriever = ParentDocumentRetriever(
            vectorstore=self.vectorstore,
            docstore=self.store,
            child_splitter=self.child_splitter,
            parent_splitter=self.parent_splitter,
        )

    async def add_documents(self, documents: list[Any]) -> None:
        """Add documents using the parent-document pattern."""
        self._ensure_initialized()
        if not self.retriever:
            raise RuntimeError("Vector retriever not initialized")
        self.logger.info("Adding %s documents to knowledge base", len(documents))
        self.retriever.add_documents(documents, ids=None)

    async def search(self, query: str, k: int = 3) -> list[dict[str, Any]]:
        """Perform retrieval without logging raw user queries."""
        self._ensure_initialized()
        if not self.retriever:
            return []
        query_hash = hashlib.sha256(query.encode("utf-8")).hexdigest()[:12]
        self.logger.info("Core knowledge search query_hash=%s k=%s", query_hash, k)
        docs = self.retriever.get_relevant_documents(query)
        results: list[dict[str, Any]] = []
        for doc in docs[:k]:
            results.append(
                {
                    "content": doc.page_content,
                    "metadata": doc.metadata,
                    "source": doc.metadata.get("source", "Unknown Contract"),
                }
            )
        return results


def get_memory() -> GerepVectorStore:
    """Lazy initialization singleton."""
    if not hasattr(get_memory, "_instance"):
        get_memory._instance = GerepVectorStore()
    return get_memory._instance
