"""Query analytics for optimization insights."""
import logging
from datetime import datetime
from typing import List, Dict, Any
from collections import Counter

logger = logging.getLogger(__name__)


class QueryAnalytics:
    """Track and analyze queries for optimization."""
    
    def __init__(self):
        self._queries: List[Dict] = []
    
    async def record_query(self, query: str, user_id: str, latency_ms: float, success: bool = True):
        """Record query metadata."""
        self._queries.append({
            "query": query[:100],
            "user_id": user_id,
            "latency_ms": latency_ms,
            "success": success,
            "timestamp": datetime.utcnow()
        })
        # Keep only last 10000
        if len(self._queries) > 10000:
            self._queries = self._queries[-5000:]
    
    async def get_top_queries(self, limit: int = 10) -> List[Dict]:
        """Get most frequent queries."""
        query_texts = [q["query"] for q in self._queries]
        counts = Counter(query_texts)
        return [{"query": q, "count": c} for q, c in counts.most_common(limit)]
    
    async def get_avg_latency(self) -> float:
        """Get average latency."""
        if not self._queries:
            return 0.0
        total = sum(q["latency_ms"] for q in self._queries)
        return total / len(self._queries)
    
    async def get_success_rate(self) -> float:
        """Get success rate."""
        if not self._queries:
            return 0.0
        successful = sum(1 for q in self._queries if q["success"])
        return successful / len(self._queries)


# Global singleton
_analytics: QueryAnalytics = None


def get_query_analytics() -> QueryAnalytics:
    """Get the global query analytics instance."""
    global _analytics
    if _analytics is None:
        _analytics = QueryAnalytics()
    return _analytics