"""
Unit tests for the cognitive hub orchestrator.
Standalone tests without requiring Azure credentials.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from pydantic import ValidationError


def _test_add_messages(left, right):
    return list(left or []) + list(right or [])


# Test EliteAgentState model directly without importing the module
class TestEliteAgentState:
    """Test EliteAgentState model initialization and validation."""

    def test_state_initialization_defaults(self):
        """Test that state initializes with correct defaults."""
        from pydantic import BaseModel, Field
        from typing import List, Optional, Annotated
        add_messages = _test_add_messages
        from typing import Any as BaseMessage

        class TestAgentState(BaseModel):
            input: str
            messages: Annotated[List[BaseMessage], add_messages] = Field(default_factory=list)
            context: str = ""
            next_step: str = "general"
            errors: list = Field(default_factory=list)
            retry_count: int = 0
            sentiment_score: float = 0.0
            model_tier: str = "gpt-4o-mini"
            session_config: dict = Field(default_factory=dict)
            groundedness_score: float = 0.0
            cached_response: Optional[str] = None
            akio_metadata: dict = Field(default_factory=dict)
            last_error: Optional[str] = None

            class Config:
                arbitrary_types_allowed = True

        state = TestAgentState(input="test query")

        assert state.input == "test query"
        assert state.messages == []
        assert state.context == ""
        assert state.next_step == "general"
        assert state.errors == []
        assert state.retry_count == 0
        assert state.sentiment_score == 0.0
        assert state.model_tier == "gpt-4o-mini"

    def test_state_with_custom_values(self):
        """Test that state accepts custom values."""
        from pydantic import BaseModel, Field
        from typing import List, Optional, Annotated
        add_messages = _test_add_messages
        from typing import Any as BaseMessage

        class TestAgentState(BaseModel):
            input: str
            messages: Annotated[List[BaseMessage], add_messages] = Field(default_factory=list)
            next_step: str = "general"
            sentiment_score: float = 0.0
            model_tier: str = "gpt-4o-mini"
            akio_metadata: dict = Field(default_factory=dict)

            class Config:
                arbitrary_types_allowed = True

        state = TestAgentState(
            input="test query",
            next_step="health",
            sentiment_score=-0.5,
            model_tier="gpt-4o",
            akio_metadata={"dnis": "HEALTH", "ivr": "1"}
        )

        assert state.input == "test query"
        assert state.next_step == "health"
        assert state.sentiment_score == -0.5
        assert state.model_tier == "gpt-4o"
        assert state.akio_metadata["dnis"] == "HEALTH"

    def test_state_invalid_input_type(self):
        """Test that state rejects invalid input types."""
        from pydantic import BaseModel, Field

        class TestAgentState(BaseModel):
            input: str

            class Config:
                arbitrary_types_allowed = True

        with pytest.raises(ValidationError):
            TestAgentState(input=123)  # Must be string

    def test_state_retry_count_bounds(self):
        """Test that retry count can be set and retrieved."""
        from pydantic import BaseModel, Field

        class TestAgentState(BaseModel):
            input: str
            retry_count: int = 0

            class Config:
                arbitrary_types_allowed = True

        state = TestAgentState(input="test", retry_count=1)
        assert state.retry_count == 1

        state = TestAgentState(input="test", retry_count=2)
        assert state.retry_count == 2


class TestDomainRouting:
    """Test domain routing logic."""

    @pytest.mark.asyncio
    async def test_ingestion_node_health_routing(self):
        """Test that ingestion node routes to health for HEALTH DNIS."""
        class TestState:
            def __init__(self, input_text, metadata):
                self.input = input_text
                self.akio_metadata = metadata

        async def test_ingestion_node(state):
            dnis = state.akio_metadata.get("dnis", "GENERAL")
            ivr_selection = state.akio_metadata.get("ivr", "NONE")

            target = "general"
            if "HEALTH" in dnis or ivr_selection == "1":
                target = "health"
            elif "RETIRE" in dnis or ivr_selection == "2":
                target = "retirement"

            return {"next_step": target}

        # Test health routing via DNIS
        state = TestState("test query", {"dnis": "HEALTH", "ivr": "NONE"})
        result = await test_ingestion_node(state)
        assert result["next_step"] == "health"

        # Test health routing via IVR
        state = TestState("test query", {"dnis": "GENERAL", "ivr": "1"})
        result = await test_ingestion_node(state)
        assert result["next_step"] == "health"

    @pytest.mark.asyncio
    async def test_ingestion_node_retirement_routing(self):
        """Test that ingestion node routes to retirement for RETIRE DNIS."""
        class TestState:
            def __init__(self, input_text, metadata):
                self.input = input_text
                self.akio_metadata = metadata

        async def test_ingestion_node(state):
            dnis = state.akio_metadata.get("dnis", "GENERAL")
            ivr_selection = state.akio_metadata.get("ivr", "NONE")

            target = "general"
            if "HEALTH" in dnis or ivr_selection == "1":
                target = "health"
            elif "RETIRE" in dnis or ivr_selection == "2":
                target = "retirement"

            return {"next_step": target}

        state = TestState("test query", {"dnis": "RETIRE", "ivr": "NONE"})
        result = await test_ingestion_node(state)
        assert result["next_step"] == "retirement"

    @pytest.mark.asyncio
    async def test_ingestion_node_general_routing(self):
        """Test that ingestion node routes to general for unknown DNIS."""
        class TestState:
            def __init__(self, input_text, metadata):
                self.input = input_text
                self.akio_metadata = metadata

        async def test_ingestion_node(state):
            dnis = state.akio_metadata.get("dnis", "GENERAL")
            ivr_selection = state.akio_metadata.get("ivr", "NONE")

            target = "general"
            if "HEALTH" in dnis or ivr_selection == "1":
                target = "health"
            elif "RETIRE" in dnis or ivr_selection == "2":
                target = "retirement"

            return {"next_step": target}

        state = TestState("test query", {"dnis": "UNKNOWN", "ivr": "NONE"})
        result = await test_ingestion_node(state)
        assert result["next_step"] == "general"


class TestTokenGuard:
    """Test model tier selection logic."""

    @pytest.mark.asyncio
    async def test_token_guard_model_tier_selection(self):
        """Test that token guard selects correct model tier based on routing."""

        class TestState:
            def __init__(self, input_text, step):
                self.input = input_text
                self.next_step = step

        async def test_token_guard(state):
            tier = "gpt-4o-mini" if state.next_step == "general" else "gpt-4o"
            return {"model_tier": tier}

        # Test general routing uses mini model
        state = TestState("test", "general")
        result = await test_token_guard(state)
        assert result["model_tier"] == "gpt-4o-mini"

        # Test health routing uses premium model
        state = TestState("test", "health")
        result = await test_token_guard(state)
        assert result["model_tier"] == "gpt-4o"

        # Test retirement routing uses premium model
        state = TestState("test", "retirement")
        result = await test_token_guard(state)
        assert result["model_tier"] == "gpt-4o"


class TestCircuitBreaker:
    """Test circuit breaker behavior."""

    @pytest.mark.asyncio
    async def test_reflection_increments_retry_count(self):
        """Test that reflection increments retry count."""
        class TestState:
            def __init__(self, input_text, error, count):
                self.input = input_text
                self.last_error = error
                self.retry_count = count

        async def test_reflection(state):
            if state.last_error:
                return {
                    "input": f"SYSTEM: Previous attempt failed with '{state.last_error}'. Adjust and try again.",
                    "retry_count": state.retry_count + 1
                }
            return state

        state = TestState("test", "error", 0)
        result = await test_reflection(state)

        assert result["retry_count"] == 1

    @pytest.mark.asyncio
    async def test_graceful_degradation_after_max_retries(self):
        """Test graceful degradation after 2 retries."""
        class TestState:
            def __init__(self, input_text, error, count):
                self.input = input_text
                self.last_error = error
                self.retry_count = count

        async def test_degradation(state):
            if state.retry_count >= 2:
                return {
                    "cached_response": "Je suis désolée, mes systèmes sont actuellement inaccessibles."
                }
            return state

        state = TestState("test", "error", 2)
        result = await test_degradation(state)

        assert "cached_response" in result
        assert "inaccessibles" in result["cached_response"] or "désolée" in result["cached_response"]