"""
Base MCP Connector class for all MCP implementations.
Defines the common interface that all MCP connectors must implement.
'Diamond Grade' Update: Added Resilience Layer (Circuit Breaker & Retries).
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, Callable
import logging
import functools
try:
    from tenacity import AsyncRetrying, stop_after_attempt, wait_exponential
except Exception:  # pragma: no cover - local audit fallback when optional deps are absent
    def stop_after_attempt(attempts: int):
        return None

    def wait_exponential(*args, **kwargs):
        return None

    class AsyncRetrying:
        def __init__(self, *args, **kwargs):
            self.reraise = kwargs.get("reraise", True)

        async def __call__(self, func, *args, **kwargs):
            return await func(*args, **kwargs)

try:
    from purgatory import AsyncCircuitBreakerFactory
except Exception:  # pragma: no cover - local audit fallback when optional deps are absent
    class _NoopAsyncCircuitBreaker:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class AsyncCircuitBreakerFactory:
        async def get_breaker(self, *args, **kwargs):
            return _NoopAsyncCircuitBreaker()
from ..utils.azure_secrets import secret_manager
from ..utils.config import assert_no_mock_in_production, get_settings

logger = logging.getLogger(__name__)

# Global Factory for Circuit Breakers (Shared across all connectors)
cb_factory = AsyncCircuitBreakerFactory()

class BaseMCPConnector(ABC):
    """
    Abstract base class for Model Context Protocol (MCP) connectors.
    Each connector implements specific read/write operations to a backend system.
    """

    def __init__(self, config: Dict[str, Any]):
        """
        Initialize the MCP connector with configuration.
        """
        self.config = config
        self.secret_manager = secret_manager
        self.logger = logging.getLogger(self.__class__.__name__)
        self.logger.info(f"Initializing {self.__class__.__name__}")
        self.name = self.__class__.__name__
        self.settings = get_settings()

    def assert_mock_allowed(self, use_mock: bool) -> None:
        assert_no_mock_in_production(use_mock, self.name)

    async def resilient_call(self, func: Callable, *args, **kwargs) -> Any:
        """
        Wraps a function call with both a Circuit Breaker and a Retry policy.
        Pattern: Circuit Breaker (Outer) -> Retry (Inner)
        """
        # 1. Get or create the breaker for this specific connector
        breaker = await cb_factory.get_breaker(self.name, threshold=5, ttl=30)
        
        # 2. Define the retry policy (Tenacity)
        # We retry on transient errors (Timeout, Connection, etc.)
        # Business errors (404, 403, 400) should NOT be retried.
        retryer = AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=1, min=2, max=10),
            # In a real app, refine which exceptions to retry based on the library (httpx, oracledb)
            # For now, retry on base Exception but ideally catch specific transient types
            reraise=True
        )

        try:
            async with breaker:
                return await retryer(func, *args, **kwargs)
        except Exception as e:
            self.logger.exception("Resilient call failed connector=%s", self.name)
            raise

    @abstractmethod
    async def read(self, query: Dict[str, Any]) -> Dict[str, Any]:
        """Read data from the connected system."""
        pass

    @abstractmethod
    async def write(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Write data to the connected system."""
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Check the health of the connection."""
        pass

    async def close(self):
        """Close any open connections or cleanup resources."""
        self.logger.info(f"Closing {self.__class__.__name__}")