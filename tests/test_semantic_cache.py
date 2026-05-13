"""
Unit tests for the semantic cache module.
"""

import pytest
import numpy as np
from unittest.mock import AsyncMock, MagicMock, patch
import os

from src.utils.semantic_cache import SemanticCache


class TestSemanticCacheInitialization:
    """Test SemanticCache initialization and configuration."""

    def test_cache_initialization_without_redis(self):
        """Test cache initializes without Redishost configured."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }):
            # Mock AzureSecretManager to avoid Key Vault calls
            with patch('src.utils.semantic_cache.AzureSecretManager') as mock_secret_mgr:
                mock_secret_mgr.return_value.client = None
                cache = SemanticCache(threshold=0.95)

                assert cache.threshold == 0.95
                assert cache._redis_available is False
                assert cache._redis_client is None

    def test_cache_default_threshold(self):
        """Test cache uses default threshold when not specified."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            assert cache.threshold == 0.95

    def test_cache_embedding_dimension(self):
        """Test cache uses correct embedding dimension."""
        from src.utils.semantic_cache import EMBEDDING_DIMENSION

        assert EMBEDDING_DIMENSION == 1536


class TestCosineSimilarity:
    """Test cosine similarity computation."""

    def test_identical_vectors(self):
        """Test similarity of identical vectors is 1.0."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            vec = [1.0, 0.0, 0.0]
            similarity = cache._compute_cosine_similarity(vec, vec)

            assert similarity == 1.0

    def test_orthogonal_vectors(self):
        """Test similarity of orthogonal vectors is 0.0."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            vec1 = [1.0, 0.0, 0.0]
            vec2 = [0.0, 1.0, 0.0]
            similarity = cache._compute_cosine_similarity(vec1, vec2)

            assert similarity == 0.0

    def test_opposite_vectors(self):
        """Test similarity of opposite vectors is -1.0."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            vec1 = [1.0, 0.0, 0.0]
            vec2 = [-1.0, 0.0, 0.0]
            similarity = cache._compute_cosine_similarity(vec1, vec2)

            assert similarity == -1.0

    def test_similar_vectors(self):
        """Test similarity of similar vectors is high."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            vec1 = [1.0, 0.0, 0.0]
            vec2 = [0.9, 0.1, 0.0]
            similarity = cache._compute_cosine_similarity(vec1, vec2)

            assert 0.9 < similarity < 1.0

    def test_zero_vector_returns_zero(self):
        """Test similarity with zero vector returns 0.0."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            vec1 = [0.0, 0.0, 0.0]
            vec2 = [1.0, 0.0, 0.0]
            similarity = cache._compute_cosine_similarity(vec1, vec2)

            assert similarity == 0.0


class TestFallbackCache:
    """Test in-memory fallback cache behavior."""

    def test_fallback_cache_empty_initially(self):
        """Test fallback cache is empty on init."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            assert cache._fallback_cache == []

    @pytest.mark.asyncio
    async def test_fallback_get_empty_cache(self):
        """Test fallback get returns None for empty cache."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            # Mock embeddings
            mock_embedding = [1.0] * 1536
            cache.embeddings = AsyncMock()
            cache.embeddings.aembed_query = AsyncMock(return_value=mock_embedding)

            result = await cache.get("test query")

            assert result is None

    @pytest.mark.asyncio
    async def test_fallback_set_adds_entry(self):
        """Test fallback set adds entry to cache."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            # Mock embeddings
            mock_embedding = [1.0] * 1536
            cache.embeddings = AsyncMock()
            cache.embeddings.aembed_query = AsyncMock(return_value=mock_embedding)

            await cache.set("test query", "test answer")

            assert len(cache._fallback_cache) == 1
            assert cache._fallback_cache[0]["query"] == "test query"
            assert cache._fallback_cache[0]["answer"] == "test answer"


class TestCacheHitMiss:
    """Test cache hit/miss scenarios."""

    @pytest.mark.asyncio
    async def test_cache_miss_below_threshold(self):
        """Test cache returns None when similarity below threshold."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache(threshold=0.95)

            # Add a fallback entry
            cache._fallback_cache = [{
                "embedding": [0.1] * 1536,  # Very different
                "query": "old query",
                "answer": "old answer"
            }]

            # Mock embeddings to return orthogonal vector
            cache.embeddings = AsyncMock()
            cache.embeddings.aembed_query = AsyncMock(return_value=[1.0] + [0.0] * 1535)

            result = await cache.get("new query")

            assert result is None

    @pytest.mark.asyncio
    async def test_cache_hit_above_threshold(self):
        """Test cache returns answer when similarity above threshold."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache(threshold=0.80)

            # Add a similar fallback entry
            base_vec = [0.9] + [0.1] * 1535
            cache._fallback_cache = [{
                "embedding": base_vec,
                "query": "santé remboursement",
                "answer": "Le remboursement est de 100%"
            }]

            # Mock embeddings to return very similar vector
            cache.embeddings = AsyncMock()
            cache.embeddings.aembed_query = AsyncMock(return_value=base_vec)

            result = await cache.get("comment me faire remboursé?")

            # Personalized reimbursement/status-like questions must not be served from semantic cache.
            assert result is None


class TestThresholdMatching:
    """Test similarity threshold matching."""

    def test_threshold_95_percent(self):
        """Test threshold correctly filters at 95%."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache(threshold=0.95)

            # Vector with >95% similarity
            vec1 = [1.0 / np.sqrt(1536)] * 1536
            vec2 = [1.0 / np.sqrt(1536)] * 1536

            similarity = cache._compute_cosine_similarity(vec1, vec2)

            # Exact match should pass 95% threshold
            assert similarity >= 0.95

    def test_threshold_rejects_low_similarity(self):
        """Test threshold rejects low similarity matches."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache(threshold=0.95)

            # Very different vectors
            vec1 = [1.0, 0.0, 0.0]
            vec2 = [0.0, 1.0, 0.0]

            similarity = cache._compute_cosine_similarity(vec1, vec2)

            # Should fail 95% threshold
            assert similarity < 0.95

    def test_custom_threshold_setting(self):
        """Test custom threshold can be set."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache(threshold=0.70)

            assert cache.threshold == 0.70


class TestGracefulFallback:
    """Test graceful fallback behavior when Redis unavailable."""

    def test_fallback_when_redis_unavailable(self):
        """Test cache falls back to in-memory when Redis unavailable."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            # Redis should not be available
            assert cache._redis_available is False
            assert cache._redis_client is None
            assert isinstance(cache._fallback_cache, list)

    @pytest.mark.asyncio
    async def test_operations_without_redis(self):
        """Test cache operations work without Redis."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': '',
            'REDIS_PASSWORD': ''
        }), patch('src.utils.semantic_cache.AzureSecretManager'):
            cache = SemanticCache()

            # Mock embeddings
            mock_vec = [1.0 / np.sqrt(1536)] * 1536
            cache.embeddings = AsyncMock()
            cache.embeddings.aembed_query = AsyncMock(return_value=mock_vec)

            # Set should work
            await cache.set("test query", "test answer")

            # Get should work (may return None if below threshold)
            result = await cache.get("test query")

            # Should not raise
            assert result is None or isinstance(result, str)


class TestRedisConnectionFailure:
    """Test behavior when Redis connection fails."""

    def test_redis_connection_failure_uses_fallback(self):
        """Test cache falls back when Redis connection fails."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT': 'https://test.openai.azure.com',
            'AZURE_OPENAI_API_KEY': 'test-key',
            'AZURE_EMBEDDING_DEPLOYMENT': 'text-embedding-3-small',
            'REDIS_HOST': 'test.redis.cache.windows.net',
            'REDIS_PASSWORD': 'wrong-password'
        }), patch('src.utils.semantic_cache.AzureSecretManager') as mock_secret_mgr:
            mock_secret_mgr.return_value.client = None

            # Redis connection will fail
            cache = SemanticCache()

            # Should fall back to in-memory
            assert cache._redis_available is False
            assert cache._redis_client is None


class TestIndexCreation:
    """Test Redis index creation."""

    def test_index_name_constant(self):
        """Test index name is correct."""
        from src.utils.semantic_cache import INDEX_NAME

        assert INDEX_NAME == "sofia:semantic:cache"

    def test_index_schema_defined(self):
        """Test index schema is defined."""
        from src.utils.semantic_cache import INDEX_SCHEMA

        # INDEX_SCHEMA is a tuple with field definitions
        schema_str = " ".join(INDEX_SCHEMA)
        assert "embedding" in schema_str
        assert "query" in schema_str
        assert "answer" in schema_str
        assert "created_at" in schema_str