"""
Unit tests for the resilience router module.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
import os

from src.utils.resilience import EliteResilienceRouter


class TestEliteResilienceRouter:
    """Test EliteResilienceRouter initialization and failover logic."""

    def test_router_initialization_with_env_vars(self):
        """Test router initializes with environment variables."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': 'https://primary.openai.azure.com',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': 'https://secondary.openai.azure.com',
            'KEY_0': 'test-key-0',
            'KEY_1': 'test-key-1',
            'KEY_2': 'test-key-2'
        }):
            router = EliteResilienceRouter()
            
            assert len(router.endpoints) == 3
            assert "primary.openai.azure.com" in router.endpoints[0]
            assert "secondary.openai.azure.com" in router.endpoints[1]
            assert "fallback.provider.com" in router.endpoints[2]

    def test_router_handles_missing_env_vars(self):
        """Test router handles missing environment variables gracefully."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': '',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': '',
            'KEY_0': 'test-key-0',
            'KEY_1': 'test-key-1',
            'KEY_2': 'test-key-2'
        }):
            router = EliteResilienceRouter()
            
            # Should have None clients for empty endpoints
            assert router.clients[0] is None or router.clients[1] is None

    def test_router_endpoint_count(self):
        """Test router has correct number of endpoints."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': 'https://primary.example.com',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': 'https://secondary.example.com',
            'KEY_0': 'key0',
            'KEY_1': 'key1',
            'KEY_2': 'key2'
        }):
            router = EliteResilienceRouter()
            
            # Should have 3 endpoints (2 from env + 1 fallback)
            assert len(router.endpoints) == 3

    def test_router_fallback_endpoint(self):
        """Test router includes fallback endpoint."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': 'https://primary.example.com',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': 'https://secondary.example.com',
            'KEY_0': 'key0',
            'KEY_1': 'key1',
            'KEY_2': 'key2'
        }):
            router = EliteResilienceRouter()
            
            assert router.endpoints[2] == "https://fallback.provider.com"

    @pytest.mark.asyncio
    async def test_completion_with_failover_success_first(self):
        """Test failover succeeds on first endpoint."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': 'https://primary.example.com',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': 'https://secondary.example.com',
            'KEY_0': 'key0',
            'KEY_1': 'key1',
            'KEY_2': 'key2'
        }):
            router = EliteResilienceRouter()
            
            # Mock successful response from first client
            mock_response = MagicMock()
            mock_response.choices = [MagicMock(message=MagicMock(content="success"))]
            
            router.clients = [
                AsyncMock(),
                AsyncMock()
            ]
            router.clients[0].chat.completions.create = AsyncMock(return_value=mock_response)
            
            messages = [{"role": "user", "content": "test"}]
            result = await router.completion_with_failover(messages)
            
            assert router.clients[0].chat.completions.create.called

    @pytest.mark.asyncio
    async def test_completion_with_failover_429_handling(self):
        """Test failover handles 429 rate limit with backoff."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': 'https://primary.example.com',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': 'https://secondary.example.com',
            'KEY_0': 'key0',
            'KEY_1': 'key1',
            'KEY_2': 'key2'
        }):
            router = EliteResilienceRouter()
            
            # First client raises 429, second succeeds
            error_429 = Exception("Rate limit exceeded (429)")
            success_response = MagicMock()
            success_response.choices = [MagicMock(message=MagicMock(content="success"))]
            
            router.clients = [
                AsyncMock(),
                AsyncMock()
            ]
            router.clients[0].chat.completions.create = AsyncMock(side_effect=error_429)
            router.clients[1].chat.completions.create = AsyncMock(return_value=success_response)
            
            messages = [{"role": "user", "content": "test"}]
            result = await router.completion_with_failover(messages)
            
            assert router.clients[1].chat.completions.create.called

    @pytest.mark.asyncio
    async def test_completion_with_failover_all_fail(self):
        """Test failover raises when all endpoints fail."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': 'https://primary.example.com',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': 'https://secondary.example.com',
            'KEY_0': 'key0',
            'KEY_1': 'key1',
            'KEY_2': 'key2'
        }):
            router = EliteResilienceRouter()
            
            error = Exception("All endpoints failed")
            
            router.clients = [
                AsyncMock(),
                AsyncMock()
            ]
            router.clients[0].chat.completions.create = AsyncMock(side_effect=error)
            router.clients[1].chat.completions.create = AsyncMock(side_effect=error)
            
            messages = [{"role": "user", "content": "test"}]
            
            with pytest.raises(Exception) as exc_info:
                await router.completion_with_failover(messages)
            
            assert "failed" in str(exc_info.value).lower() or "All" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_completion_with_failover_logs_attempts(self):
        """Test failover logs each endpoint attempt."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': 'https://primary.example.com',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': 'https://secondary.example.com',
            'KEY_0': 'key0',
            'KEY_1': 'key1',
            'KEY_2': 'key2'
        }), patch('src.utils.resilience.logging') as mock_logging:
            router = EliteResilienceRouter()
            
            error = Exception("Endpoint failed")
            success_response = MagicMock()
            success_response.choices = [MagicMock(message=MagicMock(content="success"))]
            
            router.clients = [
                AsyncMock(),
                AsyncMock()
            ]
            router.clients[0].chat.completions.create = AsyncMock(side_effect=error)
            router.clients[1].chat.completions.create = AsyncMock(return_value=success_response)
            
            messages = [{"role": "user", "content": "test"}]
            await router.completion_with_failover(messages)
            
            assert mock_logging.info.called or mock_logging.warning.called


class TestResilienceLogging:
    """Test resilience router logging behavior."""

    @pytest.mark.asyncio
    async def test_logs_endpoint_switching(self):
        """Test that endpoint switching is logged."""
        with patch.dict(os.environ, {
            'AZURE_OPENAI_ENDPOINT_PRIMARY': 'https://primary.example.com',
            'AZURE_OPENAI_ENDPOINT_SECONDARY': 'https://secondary.example.com',
            'KEY_0': 'key0',
            'KEY_1': 'key1',
            'KEY_2': 'key2'
        }), patch('src.utils.resilience.logging') as mock_logging:
            router = EliteResilienceRouter()
            
            success_response = MagicMock()
            success_response.choices = [MagicMock(message=MagicMock(content="success"))]
            
            router.clients = [
                AsyncMock(),
                AsyncMock()
            ]
            router.clients[0].chat.completions.create = AsyncMock(return_value=success_response)
            
            messages = [{"role": "user", "content": "test"}]
            await router.completion_with_failover(messages)
            
            # Should log trying endpoint
            assert mock_logging.info.called


class TestResilienceConfiguration:
    """Test resilience router configuration."""

    def test_handles_empty_endpoints(self):
        """Test router handles empty endpoints."""
        # Use patch.dict for safe environment isolation
        with patch.dict(os.environ, {
            'KEY_0': 'key0',
            'KEY_1': 'key1',
            'KEY_2': 'key2'
        }, clear=True):
            # Remove endpoint vars by not including them
            router = EliteResilienceRouter()

            # Should skip empty endpoints - at least fallback should work
            assert router.endpoints[2] == "https://fallback.provider.com"