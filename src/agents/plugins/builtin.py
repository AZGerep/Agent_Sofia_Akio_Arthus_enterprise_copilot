"""
Built-in Plugins for Agent Platform.

Phase 14: Dynamism implementation.

Provides:
- Rate limiter: Throttle requests per user_id  
- Cache warmer: Pre-load frequent queries
- Response formatter: Structure output
"""

import time
import logging
from typing import Dict, Any, List, Optional
from collections import defaultdict

from .base import Plugin, PluginConfig, PluginError


logger = logging.getLogger(__name__)


class RateLimiterPlugin(Plugin):
    """Plugin to throttle requests per user_id."""
    
    name = "rate_limiter"
    version = "1.0.0"
    
    def __init__(self, max_requests: int = 100, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._requests: Dict[str, List[float]] = defaultdict(list)
    
    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute rate limiting check."""
        user_id = input_data.get("user_id", "anonymous")
        now = time.time()
        
        # Clean old requests outside window
        self._requests[user_id] = [
            ts for ts in self._requests[user_id]
            if now - ts < self.window_seconds
        ]
        
        # Check limit
        if len(self._requests[user_id]) >= self.max_requests:
            raise PluginError(f"Rate limit exceeded: {self.max_requests} requests per {self.window_seconds}s")
        
        # Record this request
        self._requests[user_id].append(now)
        
        return {"allowed": True, "remaining": self.max_requests - len(self._requests[user_id])}


class CacheWarmerPlugin(Plugin):
    """Plugin to pre-load frequent queries into semantic cache."""
    
    name = "cache_warmer"
    version = "1.0.0"
    
    def __init__(self, frequent_queries: Optional[List[str]] = None):
        self.frequent_queries = frequent_queries or [
            "comment fonctionne ma mutuelle",
            "statut de mon remboursement",
            "comment résilier mon contrat",
            "projection retraite",
        ]
    
    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute cache warming."""
        # In production, this would pre-populate the semantic cache
        return {
            "warmed_queries": len(self.frequent_queries),
            "queries": self.frequent_queries
        }


class ResponseFormatterPlugin(Plugin):
    """Plugin to structure response output."""
    
    name = "response_formatter"
    version = "1.0.0"
    
    def __init__(self, format_type: str = "standard"):
        self.format_type = format_type
    
    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Format response."""
        raw_response = input_data.get("raw_response", "")
        
        if self.format_type == "standard":
            # Standard formatting
            return {
                "formatted": raw_response,
                "citations": input_data.get("citations", []),
                "metadata": {
                    "format_version": "1.0",
                    "agent": input_data.get("agent", "unknown")
                }
            }
        elif self.format_type == "brief":
            return {"response": raw_response[:500]}
        
        return {"response": raw_response}


# Plugin registry
BUILTIN_PLUGINS: Dict[str, type] = {
    "rate_limiter": RateLimiterPlugin,
    "cache_warmer": CacheWarmerPlugin,
    "response_formatter": ResponseFormatterPlugin,
}


def get_plugin(name: str, config: Optional[Dict[str, Any]] = None) -> Plugin:
    """Get a plugin instance by name."""
    plugin_class = BUILTIN_PLUGINS.get(name)
    if not plugin_class:
        raise PluginError(f"Unknown plugin: {name}")
    
    plugin_config = config or {}
    return plugin_class(**plugin_config)