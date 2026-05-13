"""Semantic cache with Redis Stack when available and safe in-memory fallback."""
from __future__ import annotations

import logging
import os
import time
from typing import Any, List, Optional

import numpy as np
try:
    import redis
except Exception:  # pragma: no cover - dependency can be absent in lightweight test environments
    redis = None  # type: ignore

try:
    from langchain_openai import AzureOpenAIEmbeddings
except Exception:  # pragma: no cover
    AzureOpenAIEmbeddings = None  # type: ignore

from src.utils.config import get_settings
from src.domain.cache_policy import evaluate_cache_policy
from src.infrastructure.azure_openai_factory import create_embedding_model

logger = logging.getLogger(__name__)
INDEX_NAME = "sofia:semantic:cache"
EMBEDDING_DIMENSION = 1536
INDEX_SCHEMA = ("embedding", "VECTOR", "query", "TEXT", "answer", "TEXT", "created_at", "NUMERIC")

class AzureSecretManager:  # legacy compatibility; runtime config is env/managed identity driven
    def __init__(self, *args: Any, **kwargs: Any):
        self.client = None



class SemanticCache:
    def __init__(self, threshold: float | None = None):
        self.settings = get_settings()
        self.threshold = threshold if threshold is not None else self.settings.semantic_cache_threshold
        self._embeddings: Any | None = None
        self._redis_client: Optional[Any] = None
        self._connection_pool: Optional[Any] = None
        self._redis_available = False
        self._fallback_cache: list[dict[str, Any]] = []
        self._init_redis()

    @property
    def embeddings(self) -> Any:
        if AzureOpenAIEmbeddings is None:
            class _MissingEmbeddings:
                async def aembed_query(self, _query: str):
                    raise RuntimeError("langchain_openai is required for semantic embeddings")
            if self._embeddings is None:
                self._embeddings = _MissingEmbeddings()
            return self._embeddings
        if self._embeddings is None:
            self._embeddings = create_embedding_model()
        return self._embeddings

    @embeddings.setter
    def embeddings(self, value: Any) -> None:
        self._embeddings = value

    def _init_redis(self) -> None:
        host = os.getenv("REDIS_HOST") or os.getenv("REDIS_CACHE_NAME", "")
        password = os.getenv("REDIS_PASSWORD") or os.getenv("REDIS_CACHE_KEY")
        if redis is None:
            logger.warning("redis package is not installed; semantic cache will use memory fallback only")
            return
        if not host or not password:
            if self.settings.is_production:
                logger.warning("Redis semantic cache not configured in production; cache will be disabled")
            return
        if not host.endswith(".redis.cache.windows.net") and "." not in host:
            host = f"{host}.redis.cache.windows.net"
        port = int(os.getenv("REDIS_PORT", "6380"))
        use_ssl = os.getenv("REDIS_SSL", "true").lower() in {"1", "true", "yes", "on"}
        scheme = "rediss" if use_ssl else "redis"
        try:
            self._connection_pool = redis.ConnectionPool.from_url(
                f"{scheme}://:{password}@{host}:{port}",
                decode_responses=False,
                socket_connect_timeout=3,
                socket_timeout=3,
                retry_on_timeout=True,
                health_check_interval=30,
            )
            self._redis_client = redis.Redis(connection_pool=self._connection_pool)
            self._redis_client.ping()
            self._redis_available = True
            self._ensure_index()
            logger.info("Redis semantic cache connected")
        except Exception as exc:
            logger.warning("Redis semantic cache unavailable: %s", exc)
            self._redis_client = None
            self._connection_pool = None
            self._redis_available = False

    def _ensure_index(self) -> None:
        if not self._redis_client:
            return
        try:
            self._redis_client.execute_command("FT.INFO", INDEX_NAME)
            return
        except Exception as exc:
            if redis is not None and isinstance(exc, getattr(redis, "ResponseError", Exception)):
                pass
            else:
                logger.debug("Redis FT.INFO failed: %s", exc)
        try:
            self._redis_client.execute_command(
                "FT.CREATE",
                INDEX_NAME,
                "ON",
                "HASH",
                "SCHEMA",
                "embedding",
                "VECTOR",
                "FLAT",
                "6",
                "TYPE",
                "FLOAT32",
                "DIM",
                str(EMBEDDING_DIMENSION),
                "DISTANCE_METRIC",
                "COSINE",
                "query",
                "TEXT",
                "answer",
                "TEXT",
                "created_at",
                "NUMERIC",
                "SORTABLE",
            )
        except Exception as exc:
            logger.warning("Redis vector index creation failed: %s", exc)

    def _compute_cosine_similarity(self, vec1: List[float], vec2: List[float]) -> float:
        v1 = np.array(vec1)
        v2 = np.array(vec2)
        norm = np.linalg.norm(v1) * np.linalg.norm(v2)
        if norm == 0:
            return 0.0
        return float(np.dot(v1, v2) / norm)

    async def _embed(self, query: str) -> list[float] | None:
        # Tests and controlled local runs may inject a mocked embeddings provider directly.
        if self._embeddings is not None:
            return await self.embeddings.aembed_query(query)
        if not self.settings.azure_openai_endpoint or (not self.settings.azure_openai_api_key and not self.settings.use_managed_identity_for_azure_openai):
            if self.settings.allow_dev_fallbacks:
                return None
            raise RuntimeError("Azure embeddings are not configured")
        return await self.embeddings.aembed_query(query)

    async def get(self, query: str, *, cache_context: dict[str, Any] | None = None) -> Optional[str]:
        policy = evaluate_cache_policy(query, **(cache_context or {}))
        if not policy.allowed:
            logger.info("Semantic cache bypassed: %s", policy.reasons)
            return None
        embedding = await self._embed(query)
        if embedding is None:
            # Dev fallback: exact normalized string cache only, no fake semantic matching.
            normalized = query.strip().lower()
            for entry in reversed(self._fallback_cache):
                if entry.get("normalized_query") == normalized:
                    return entry.get("answer")
            return None
        if self._redis_available and self._redis_client:
            try:
                return await self._redis_get(embedding)
            except Exception as exc:
                logger.warning("Redis semantic search failed: %s", exc)
                self._redis_available = False
        return self._fallback_get(embedding)

    async def _redis_get(self, query_embedding: list[float]) -> Optional[str]:
        if not self._redis_client:
            return None
        results = self._redis_client.execute_command(
            "FT.SEARCH",
            INDEX_NAME,
            "*",
            "RETURN",
            "2",
            "query",
            "answer",
            "SORTBY",
            "created_at",
            "DESC",
            "LIMIT",
            "0",
            "100",
        )
        if not results or results[0] == 0:
            return None
        best_answer = None
        best_similarity = 0.0
        for i in range(1, len(results), 2):
            key = results[i]
            fields = results[i + 1] if i + 1 < len(results) else []
            answer = None
            for j in range(0, len(fields), 2):
                field = fields[j].decode() if isinstance(fields[j], bytes) else fields[j]
                value = fields[j + 1]
                if field == "answer":
                    answer = value.decode() if isinstance(value, bytes) else value
            stored_data = self._redis_client.hgetall(key)
            embedding_bytes = stored_data.get(b"embedding") if stored_data else None
            if not answer or not embedding_bytes:
                continue
            stored_embedding = np.frombuffer(embedding_bytes, dtype=np.float32).tolist()
            similarity = self._compute_cosine_similarity(query_embedding, stored_embedding)
            if similarity >= self.threshold and similarity > best_similarity:
                best_answer = answer
                best_similarity = similarity
        return best_answer

    def _fallback_get(self, query_embedding: list[float]) -> Optional[str]:
        best_answer = None
        best_similarity = 0.0
        for entry in self._fallback_cache:
            if "embedding" not in entry:
                continue
            similarity = self._compute_cosine_similarity(query_embedding, entry["embedding"])
            if similarity >= self.threshold and similarity > best_similarity:
                best_similarity = similarity
                best_answer = entry["answer"]
        return best_answer

    async def set(self, query: str, answer: str, *, cache_context: dict[str, Any] | None = None) -> None:
        policy = evaluate_cache_policy(query, answer=answer, **(cache_context or {}))
        if not policy.allowed:
            logger.info("Semantic cache write refused: %s", policy.reasons)
            return
        embedding = await self._embed(query)
        cache_key = policy.cache_key or query.strip().lower()
        entry: dict[str, Any] = {"query": query, "normalized_query": query.strip().lower(), "cache_key": cache_key, "answer": answer}
        if embedding is not None:
            entry["embedding"] = embedding
        if embedding is not None and self._redis_available and self._redis_client:
            try:
                await self._redis_set(cache_key, answer, embedding)
                return
            except Exception as exc:
                logger.warning("Redis semantic cache set failed: %s", exc)
                self._redis_available = False
        self._fallback_cache.append(entry)
        if len(self._fallback_cache) > 1000:
            self._fallback_cache = self._fallback_cache[-1000:]

    async def _redis_set(self, query: str, answer: str, query_embedding: list[float]) -> None:
        if not self._redis_client:
            return
        key = f"{INDEX_NAME}:{int(time.time() * 1000000)}"
        self._redis_client.hset(
            key,
            mapping={
                "embedding": np.array(query_embedding, dtype=np.float32).tobytes(),
                "query": query,
                "answer": answer,
                "created_at": str(int(time.time())),
            },
        )

    def close(self) -> None:
        if self._redis_client:
            self._redis_client.close()
        if self._connection_pool:
            self._connection_pool.disconnect()


def get_semantic_cache() -> SemanticCache:
    if not hasattr(get_semantic_cache, "_instance"):
        get_semantic_cache._instance = SemanticCache()
    return get_semantic_cache._instance


def get_redis_client() -> Optional[Any]:
    cache = get_semantic_cache()
    if cache._redis_available and cache._redis_client:
        return cache._redis_client
    return None
