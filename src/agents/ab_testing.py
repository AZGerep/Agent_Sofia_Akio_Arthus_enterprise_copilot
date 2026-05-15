"""
A/B Testing Framework for Agent Platform.

Phase 14: Dynamism implementation.

Provides:
- ABTestingFramework: Create, allocate, track, and analyze A/B tests
"""

import hashlib
import logging
from typing import Dict, Any, List, Optional
from enum import Enum
from datetime import datetime
from collections import defaultdict
from pydantic import BaseModel, Field


logger = logging.getLogger(__name__)


class TestStatus(str, Enum):
    """Test status."""
    DRAFT = "draft"
    RUNNING = "running"
    COMPLETED = "completed"
    PAUSED = "paused"


class ABTest(BaseModel):
    """A/B test definition."""
    test_id: str = Field(description="Unique test identifier")
    name: str = Field(description="Test name")
    variant_a: Dict[str, Any] = Field(default_factory=dict, description="Variant A config")
    variant_b: Dict[str, Any] = Field(default_factory=dict, description="Variant B config")
    allocation: float = Field(default=0.5, description="Allocation to variant A (0.0-1.0)")
    status: TestStatus = Field(default=TestStatus.DRAFT, description="Test status")
    created_at: str = Field(description="Creation timestamp")


class ABTestingFramework:
    """
    A/B testing framework for controlled experiments.
    
    Provides:
    - create_test(): Create new A/B test
    - get_variant(): Allocate user to variant deterministically
    - track_event(): Record conversion/event
    - get_stats(): Get test statistics
    - conclude_test(): Mark test as complete
    """
    
    def __init__(self, secret_key: Optional[str] = None):
        self.secret_key = secret_key or "default_secret"
        self._tests: Dict[str, ABTest] = {}
        self._events: Dict[str, List[Dict[str, Any]]] = {}
        self._conversions: Dict[str, Dict[str, int]] = defaultdict(lambda: {"a": 0, "b": 0})
    
    def create_test(
        self,
        name: str,
        variant_a_config: Dict[str, Any],
        variant_b_config: Dict[str, Any],
        allocation: float = 0.5
    ) -> str:
        """Create a new A/B test."""
        import uuid
        test_id = f"test_{uuid.uuid4().hex[:8]}"
        
        test = ABTest(
            test_id=test_id,
            name=name,
            variant_a=variant_a_config,
            variant_b=variant_b_config,
            allocation=allocation,
            status=TestStatus.DRAFT,
            created_at=datetime.now().isoformat()
        )
        
        self._tests[test_id] = test
        self._events[test_id] = []
        
        logger.info(f"Created A/B test: {test_id} ({name})")
        return test_id
    
    def start_test(self, test_id: str) -> bool:
        """Start a test (change status to running)."""
        if test_id not in self._tests:
            return False
        
        self._tests[test_id].status = TestStatus.RUNNING
        return True
    
    def get_variant(self, test_id: str, user_id: str) -> Optional[str]:
        """
        Get variant for a user deterministically.
        
        Uses hash(user_id + test_id + secret) for deterministic allocation.
        Returns "a" or "b", or None if test not found.
        """
        if test_id not in self._tests:
            return None
        
        test = self._tests[test_id]
        
        # Deterministic hash (using SHA-256 for security compliance)
        hash_input = f"{user_id}:{test_id}:{self.secret_key}"
        hash_value = int(hashlib.sha256(hash_input.encode()).hexdigest(), 16)
        
        # Normalize to 0-1 and compare to allocation
        variant = "a" if (hash_value % 100) / 100 < test.allocation else "b"
        
        return variant
    
    def track_event(
        self,
        test_id: str,
        user_id: str,
        event_name: str,
        value: Optional[Any] = None
    ) -> bool:
        """Track an event for a test."""
        if test_id not in self._tests:
            return False
        
        variant = self.get_variant(test_id, user_id)
        if not variant:
            return False
        
        event = {
            "user_id": user_id,
            "variant": variant,
            "event_name": event_name,
            "value": value,
            "timestamp": datetime.now().isoformat()
        }
        
        self._events[test_id].append(event)
        
        # Track conversion
        if event_name in ("conversion", "convert", "success"):
            self._conversions[test_id][variant] += 1
        
        return True
    
    def get_stats(self, test_id: str) -> Optional[Dict[str, Any]]:
        """Get statistics for a test."""
        if test_id not in self._tests:
            return None
        
        test = self._tests[test_id]
        events = self._events.get(test_id, [])
        
        # Count views per variant
        views_a = sum(1 for e in events if e["variant"] == "a" and e["event_name"] == "view")
        views_b = sum(1 for e in events if e["variant"] == "b" and e["event_name"] == "view")
        
        conversions = self._conversions.get(test_id, {"a": 0, "b": 0})
        
        stats = {
            "test_id": test_id,
            "name": test.name,
            "status": test.status.value,
            "allocation": test.allocation,
            "variant_a": {
                "config": test.variant_a,
                "views": views_a,
                "conversions": conversions["a"],
                "conversion_rate": conversions["a"] / views_a if views_a > 0 else 0
            },
            "variant_b": {
                "config": test.variant_b,
                "views": views_b,
                "conversions": conversions["b"],
                "conversion_rate": conversions["b"] / views_b if views_b > 0 else 0
            }
        }
        
        return stats
    
    def conclude_test(self, test_id: str) -> Optional[Dict[str, Any]]:
        """Conclude a test and declare winner."""
        if test_id not in self._tests:
            return None
        
        stats = self.get_stats(test_id)
        if not stats:
            return None
        
        test = self._tests[test_id]
        test.status = TestStatus.COMPLETED
        
        # Determine winner
        rate_a = stats["variant_a"]["conversion_rate"]
        rate_b = stats["variant_b"]["conversion_rate"]
        
        if rate_a > rate_b:
            winner = "a"
        elif rate_b > rate_a:
            winner = "b"
        else:
            winner = "tie"
        
        result = {
            "test_id": test_id,
            "winner": winner,
            "stats": stats
        }
        
        logger.info(f"A/B test concluded: {test_id}, winner={winner}")
        return result
    
    def list_tests(self) -> List[Dict[str, Any]]:
        """List all tests."""
        return [
            {
                "test_id": t.test_id,
                "name": t.name,
                "status": t.status.value,
                "allocation": t.allocation
            }
            for t in self._tests.values()
        ]


# Global instance
_ab_framework: Optional[ABTestingFramework] = None


def get_ab_framework() -> ABTestingFramework:
    """Get the global A/B testing framework."""
    global _ab_framework
    if _ab_framework is None:
        _ab_framework = ABTestingFramework()
    return _ab_framework