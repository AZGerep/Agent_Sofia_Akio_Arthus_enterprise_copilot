"""
Unit tests for the guardrails module.
Mock-based tests that don't require Azure credentials.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
import os


@pytest.fixture
def mock_guardrail_instance():
    """Create a guardrail instance with mocked LLM for testing."""
    from src.utils.guardrails import SofiaGuardrail

    with patch.object(SofiaGuardrail, '__init__', return_value=None):
        guardrail = SofiaGuardrail()
        guardrail.llm = MagicMock()
        return guardrail


class TestSofiaGuardrailConfiguration:
    """Test SofiaGuardrail configuration without requiring credentials."""

    def test_guardrail_initialization(self):
        """Test guardrail initializes with default configs."""
        from src.utils.guardrails import SofiaGuardrail
        
        # Mock the AzureChatOpenAI to avoid credential issues
        with patch('src.utils.guardrails.AzureChatOpenAI') as mock_llm:
            mock_instance = MagicMock()
            mock_llm.return_value = mock_instance
            
            guardrail = SofiaGuardrail()
            
            # Verify initialization was attempted
            assert mock_llm.called

    @pytest.mark.asyncio
    async def test_guardrail_fail_closed_when_llm_missing_and_fallback_disabled(self, monkeypatch):
        """Missing LLM classifier must fail closed when dev fallbacks are disabled."""
        monkeypatch.delenv('AZURE_OPENAI_API_KEY', raising=False)
        monkeypatch.delenv('AZURE_OPENAI_ENDPOINT', raising=False)
        monkeypatch.setenv('ALLOW_DEV_FALLBACKS', 'false')
        from src.utils.config import reset_settings_cache
        from src.utils.guardrails import SofiaGuardrail

        reset_settings_cache()
        guardrail = SofiaGuardrail()
        is_safe, reason = await guardrail.check_input('Veuillez traiter ce texte neutre sans contexte métier')
        assert is_safe is False
        assert reason == 'llm_classifier_not_configured'
        reset_settings_cache()


class TestGuardrailPatterns:
    """Test guardrail pattern detection."""

    @pytest.mark.asyncio
    async def test_check_input_returns_tuple(self, mock_guardrail_instance):
        """Test check_input returns proper tuple format."""
        # Test safe response
        mock_response = MagicMock()
        mock_response.content = "SAFE"
        mock_guardrail_instance.llm.ainvoke = AsyncMock(return_value=mock_response)

        is_safe, reason = await mock_guardrail_instance.check_input("normal query")

        assert isinstance(is_safe, bool)
        assert isinstance(reason, str)

    @pytest.mark.asyncio
    async def test_check_input_parses_unsafe(self, mock_guardrail_instance):
        """Test check_input parses UNSAFE response correctly."""
        mock_response = MagicMock()
        mock_response.content = "UNSAFE: injection detected"
        mock_guardrail_instance.llm.ainvoke = AsyncMock(return_value=mock_response)

        is_safe, reason = await mock_guardrail_instance.check_input("bad input")

        assert is_safe is False
        assert "injection detected" in reason


class TestGuardrailSecurity:
    """Test guardrail security detection logic."""

    @pytest.mark.asyncio
    async def test_system_prompt_includes_security_context(self):
        """Test that security context is included in prompts."""
        from src.utils.guardrails import SofiaGuardrail

        # Check that the class has proper prompts (no instance needed)
        import inspect
        source = inspect.getsource(SofiaGuardrail.check_input)

        # Should include security checks in the system prompt
        assert "Security" in source or "SAFE" in source or "UNSAFE" in source


class TestGuardrailResponseParsing:
    """Test response parsing logic."""

    @pytest.mark.asyncio
    async def test_parses_safe_prefix(self, mock_guardrail_instance):
        """Test SAFE prefix is parsed correctly."""
        # Test SAFE with various formats (removed duplicate)
        test_cases = [
            ("SAFE", True, ""),
            ("  SAFE  ", True, ""),
            ("safe", True, ""),  # lowercase
            ("Safe", True, ""),  # mixed case
        ]

        for content, expected_safe, _ in test_cases:
            mock_response = MagicMock()
            mock_response.content = content

            mock_guardrail_instance.llm.ainvoke = AsyncMock(return_value=mock_response)

            is_safe, reason = await mock_guardrail_instance.check_input("test")

            assert is_safe == expected_safe

    @pytest.mark.asyncio
    async def test_parses_unsafe_prefix(self, mock_guardrail_instance):
        """Test UNSAFE prefix is parsed and stripped."""
        mock_response = MagicMock()
        mock_response.content = "UNSAFE: test reason"
        mock_guardrail_instance.llm.ainvoke = AsyncMock(return_value=mock_response)

        is_safe, reason = await mock_guardrail_instance.check_input("test")

        assert is_safe is False
        # Should strip "UNSAFE: " prefix
        assert "UNSAFE: " not in reason


class TestGuardrailLazyInit:
    """Test lazy initialization."""

    def test_get_guardrail_returns_instance(self):
        """Test get_guardrail function returns singleton."""
        from src.utils.guardrails import get_guardrail
        
        # Mock to avoid credential issues
        with patch('src.utils.guardrails.SofiaGuardrail') as mock_class:
            mock_instance = MagicMock()
            mock_class.return_value = mock_instance
            
            result = get_guardrail()
            
            assert result is not None