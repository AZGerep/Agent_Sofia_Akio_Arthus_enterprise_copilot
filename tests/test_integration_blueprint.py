from src.domain.integration_blueprint import list_integration_patterns, recommend_integration_patterns


def test_catalog_exposes_real_embedding_patterns():
    patterns = list_integration_patterns()
    ids = {item["pattern_id"] for item in patterns}

    assert "api_gateway_chat" in ids
    assert "rag_contract_qa_service" in ids
    assert "human_review_queue" in ids
    assert "mcp_tool_resource_server" in ids
    assert "workflow_orchestrator" in ids
    assert len(patterns) >= 8


def test_document_coverage_question_recommends_rag_first():
    result = recommend_integration_patterns(
        "Un conseiller veut répondre à une question sur garantie optique avec source contractuelle.",
        channels=["back-office", "portail conseiller"],
        systems=["Azure AI Search", "SharePoint"],
        needs_realtime=True,
        writes_allowed=False,
        has_human_review=True,
        maturity="staging",
        top_k=3,
    )

    top_ids = [item["pattern_id"] for item in result["recommended_patterns"]]
    assert "rag_contract_qa_service" in top_ids[:2]
    assert result["classification"]["route"] == "health"
    assert any("source" in guardrail.lower() for guardrail in result["architecture_guardrails"])


def test_sensitive_claim_without_review_penalizes_write_orchestration():
    result = recommend_integration_patterns(
        "Mon dossier invalidité prévoyance est refusé, je veux contester et mettre à jour le statut.",
        channels=["back-office"],
        systems=["Arthus", "Akio"],
        needs_realtime=False,
        writes_allowed=True,
        has_human_review=False,
        maturity="staging",
        top_k=10,
    )

    assert result["classification"]["escalation"]["required"] is True
    top_ids = [item["pattern_id"] for item in result["recommended_patterns"]]
    assert "human_review_queue" in top_ids[:2]
    orchestrator = next(item for item in result["recommended_patterns"] if item["pattern_id"] == "workflow_orchestrator")
    assert "no_review_workflow_for_high_risk_pattern" in orchestrator["fit_reasons"]
    assert any("No writes" in guardrail for guardrail in result["architecture_guardrails"])


def test_context7_mcp_use_case_recommends_mcp_server():
    result = recommend_integration_patterns(
        "Je veux que les agents développeurs récupèrent les prompts Sofia, les patterns d'intégration et les outils en MCP.",
        channels=["Cursor", "Copilot"],
        systems=["Context7", "MCP"],
        needs_realtime=False,
        writes_allowed=False,
        has_human_review=True,
        maturity="staging",
        top_k=3,
    )

    assert result["recommended_patterns"][0]["pattern_id"] == "mcp_tool_resource_server"
    assert "mcp_context7_developer_embedding" in result["recommended_patterns"][0]["fit_reasons"]
