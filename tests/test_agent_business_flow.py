import os
from unittest.mock import AsyncMock

import pytest

from src.agents.cognitive_hub import ZenithSupervisor
from src.utils.config import reset_settings_cache


@pytest.mark.asyncio
async def test_sofia_offline_health_flow_is_useful(monkeypatch):
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("ALLOW_DEV_FALLBACKS", "true")
    monkeypatch.setenv("ENVIRONMENT", "development")
    reset_settings_cache()

    hub = ZenithSupervisor()
    hub.guardrail.check_input = AsyncMock(return_value=(True, ""))
    hub.safety_auditor.check_jailbreak = AsyncMock(return_value=True)
    hub.semantic_cache.get = AsyncMock(return_value=None)
    hub.semantic_cache.set = AsyncMock(return_value=None)

    result = await hub.run("Combien je suis remboursé pour des lunettes ?", config={"configurable": {"thread_id": "t-health"}})

    assert result["classification"]["route"] == "health"
    assert result["retrieval_diagnostics"]["backend"] in {"local_lexical_knowledge", "vector_store"}
    assert "modèle Azure OpenAI" not in result["analysis"]
    assert "Limite" in result["analysis"]
    assert result["groundedness"]["score"] >= 0.25


@pytest.mark.asyncio
async def test_sofia_retirement_sensitive_case_requires_approval(monkeypatch):
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("ALLOW_DEV_FALLBACKS", "true")
    monkeypatch.setenv("ENVIRONMENT", "development")
    reset_settings_cache()

    hub = ZenithSupervisor()
    hub.guardrail.check_input = AsyncMock(return_value=(True, ""))
    hub.safety_auditor.check_jailbreak = AsyncMock(return_value=True)
    hub.semantic_cache.get = AsyncMock(return_value=None)
    hub.semantic_cache.set = AsyncMock(return_value=None)

    result = await hub.run("Mon dossier invalidité prévoyance est refusé, je veux contester.", config={"configurable": {"thread_id": "t-prev"}})

    assert result["classification"]["route"] == "retirement"
    assert result["classification"]["escalation"]["required"] is True
    assert result["waiting_for_approval"] is True
    assert "Transférer" in result["analysis"]
