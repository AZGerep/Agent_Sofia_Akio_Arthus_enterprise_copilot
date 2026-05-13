import logging
import asyncio
import time
from typing import List, Optional, Dict
from collections import defaultdict
try:
    from openai import AsyncAzureOpenAI
except Exception:  # pragma: no cover - dependency can be absent in lightweight test environments
    AsyncAzureOpenAI = None  # type: ignore
import os


class RateLimitExceeded(Exception):
    """Exception raised when rate limit is exceeded."""
    pass


class RateLimiter:
    """
    In-memory rate limiter using sliding window algorithm.
    Tracks requests per user_id with configurable limit.
    """
    
    def __init__(self, requests_per_minute: int = None):
        self.requests_per_minute = requests_per_minute or int(os.getenv("RATE_LIMIT_REQUESTS", "100"))
        self.user_requests: Dict[str, List[float]] = defaultdict(list)
    
    def check_rate_limit(self, user_id: str) -> bool:
        """
        Check if user has exceeded rate limit.
        Uses sliding window of 60 seconds.
        """
        now = time.time()
        window_start = now - 60
        
        # Clean old timestamps outside window
        self.user_requests[user_id] = [t for t in self.user_requests[user_id] if t > window_start]
        
        if len(self.user_requests[user_id]) >= self.requests_per_minute:
            return False
        
        self.user_requests[user_id].append(now)
        return True
    
    def get_remaining(self, user_id: str) -> int:
        """Get remaining requests for user in current window."""
        now = time.time()
        window_start = now - 60
        self.user_requests[user_id] = [t for t in self.user_requests[user_id] if t > window_start]
        return max(0, self.requests_per_minute - len(self.user_requests[user_id]))


# Global rate limiter instance
_rate_limiter: Optional[RateLimiter] = None


def get_rate_limiter() -> RateLimiter:
    """Get the global rate limiter instance."""
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = RateLimiter()
    return _rate_limiter

class CircuitBreaker:
    """
    Circuit breaker pattern implementation.
    Opens circuit after consecutive failures to prevent cascading failures.
    """
    
    def __init__(self, failure_threshold: int = 5, recovery_timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time: Optional[float] = None
        self.state = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
    
    def can_execute(self) -> bool:
        """Check if a request can be executed based on circuit state."""
        if self.state == "CLOSED":
            return True
        
        if self.state == "OPEN":
            if self.last_failure_time and (time.time() - self.last_failure_time) > self.recovery_timeout:
                self.state = "HALF_OPEN"
                return True
            return False
        
        return True  # HALF_OPEN allows one test request
    
    def record_success(self):
        """Record a successful request."""
        self.failure_count = 0
        self.state = "CLOSED"
    
    def record_failure(self):
        """Record a failed request."""
        self.failure_count += 1
        self.last_failure_time = time.time()
        
        if self.failure_count >= self.failure_threshold:
            self.state = "OPEN"
            logging.warning(f"[CIRCUIT_BREAKER] Opened after {self.failure_count} failures")


# Global circuit breaker instance
_circuit_breaker: Optional[CircuitBreaker] = None


def get_circuit_breaker() -> CircuitBreaker:
    """Get the global circuit breaker instance."""
    global _circuit_breaker
    if _circuit_breaker is None:
        _circuit_breaker = CircuitBreaker()
    return _circuit_breaker


class EliteResilienceRouter:
    """
    Infinite-Uptime AI Orchestrator.
    Handles Region Failover and Model redundancy.
    """
    
    # Retry configuration
    RETRY_COUNT = 3
    RETRY_DELAYS = [1, 2, 4]  # Exponential backoff: 1s, 2s, 4s
    
    # Model fallback mapping
    FALLBACK_MAP = {
        "gpt-4o": "gpt-4o-mini",
    }
    
    def __init__(self):
        self.endpoints = [
            os.getenv("AZURE_OPENAI_ENDPOINT_PRIMARY"),
            os.getenv("AZURE_OPENAI_ENDPOINT_SECONDARY"),  # failover region
            os.getenv("AZURE_OPENAI_ENDPOINT_FALLBACK") or (None if os.getenv("ENVIRONMENT", "development").lower() == "production" else "https://fallback.provider.com"),
        ]
        self.clients = [
            AsyncAzureOpenAI(api_key=os.getenv(f"KEY_{i}"), azure_endpoint=ep, api_version="2024-02-01")
            if ep and AsyncAzureOpenAI is not None else None for i, ep in enumerate(self.endpoints)
        ]
        self.circuit_breaker = get_circuit_breaker()
        self.fallback_tried: Dict[str, bool] = {}  # Track fallback attempts per request

    async def completion_with_failover(self, messages: List[dict], model: str = "gpt-4o", request_id: str = None, **kwargs):
        """
        Executes with automatic region hopping on failure.
        Includes retry with exponential backoff, model fallback, and circuit breaker.
        """
        last_error = None
        request_id = request_id or f"req_{time.time()}"
        
        # Check circuit breaker before attempting request
        if not self.circuit_breaker.can_execute():
            logging.warning("[CIRCUIT_BREAKER] circuit open request_id=%s", request_id)
            raise RuntimeError("circuit_breaker_open")
        
        # Track if fallback has been tried for this request
        fallback_tried_key = f"{request_id}_{model}"
        self.fallback_tried[fallback_tried_key] = False
        
        # Retry loop with exponential backoff
        for attempt in range(self.RETRY_COUNT):
            try:
                # Try current model
                response = await self._try_endpoint(messages, model, request_id, **kwargs)
                
                # Success - record circuit breaker success
                self.circuit_breaker.record_success()
                return response
                
            except Exception as e:
                error_str = str(e)
                last_error = e

                logging.warning("[RESILIENCE] attempt failed request_id=%s attempt=%s/%s error_type=%s", request_id, attempt + 1, self.RETRY_COUNT, type(e).__name__)

                # Check if we should try fallback model (on 429 or model unavailable)
                fallback_model = self.FALLBACK_MAP.get(model)
                if fallback_model and not self.fallback_tried.get(fallback_tried_key, False):
                    if "429" in error_str or "model_unavailable" in error_str or "resource" in error_str.lower():
                        logging.info("[RESILIENCE] attempting fallback request_id=%s from_model=%s to_model=%s", request_id, model, fallback_model)
                        self.fallback_tried[fallback_tried_key] = True
                        try:
                            response = await self._try_endpoint(messages, fallback_model, request_id, **kwargs)
                            self.circuit_breaker.record_success()
                            return response
                        except Exception as fallback_error:
                            last_error = fallback_error
                            logging.warning("[RESILIENCE] fallback failed request_id=%s model=%s", request_id, fallback_model)
                
                # If not last attempt, wait with exponential backoff
                if attempt < self.RETRY_COUNT - 1:
                    delay = self.RETRY_DELAYS[attempt]
                    logging.info("[RESILIENCE] retrying request_id=%s delay_seconds=%s", request_id, delay)
                    await asyncio.sleep(delay)
        
        # All retries exhausted - record failure in circuit breaker
        self.circuit_breaker.record_failure()
        raise last_error
    
    async def _try_endpoint(self, messages: List[dict], model: str, request_id: str, **kwargs):
        """Try a specific model/endpoint combination."""
        # Set model in kwargs if not already set
        if "model" not in kwargs:
            kwargs["model"] = model
        
        # Try each endpoint
        for i, client in enumerate(self.clients):
            if not client: continue
            
            try:
                logging.info("[RESILIENCE] trying endpoint request_id=%s endpoint_index=%s model=%s", request_id, i, model)
                response = await client.chat.completions.create(messages=messages, **kwargs)
                return response
            except Exception as e:
                error_str = str(e)
                logging.warning("[RESILIENCE] endpoint failed request_id=%s endpoint_index=%s error_type=%s", request_id, i, type(e).__name__)

                # If rate limited, briefly wait
                if "429" in error_str:
                    await asyncio.sleep(1)

        raise RuntimeError("all_endpoints_failed")

def get_resilience_router():
    """Lazy initialization for resilience router singleton."""
    if not hasattr(get_resilience_router, '_instance'):
        get_resilience_router._instance = EliteResilienceRouter()
    return get_resilience_router._instance
