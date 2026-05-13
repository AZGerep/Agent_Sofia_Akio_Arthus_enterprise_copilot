import pytest

from src.domain import classify_business_query, get_local_knowledge_base
from src.domain.business import BusinessRoute
from src.domain.response_builder import build_safe_business_answer, evaluate_groundedness
from src.agents.cognitive_hub import route_expert


def test_health_routing_and_intent_extracts_entities():
    classification = classify_business_query("Quel est le statut du remboursement dossier ABCD-12345 pour mon opticien ?")

    assert classification.route == BusinessRoute.HEALTH
    assert classification.intent in {"claim_status", "network_orientation", "coverage_explanation"}
    assert classification.escalation.required is True
    assert "individual_case" in classification.risk_flags
    assert classification.entities["claim_ids"] == ["abcd-12345"]


def test_retirement_projection_is_not_treated_as_health():
    classification = classify_business_query("Peux-tu simuler ma retraite et un arbitrage de fonds dynamique ?")

    assert classification.route == BusinessRoute.RETIREMENT
    assert classification.intent in {"retirement_projection", "arbitrage_simulation"}
    assert "mark_simulation_as_indicative" in classification.suggested_actions


def test_metadata_overrides_weak_query_signal():
    assert route_expert(dnis="SANTE", query="Bonjour") == "health"
    assert route_expert(ivr="2", query="Bonjour") == "retirement"


def test_local_knowledge_returns_source_aware_results():
    results = get_local_knowledge_base().search("remboursement optique dentaire", route="health", top_k=3)

    assert results
    assert results[0]["source"]
    assert results[0]["metadata"]["local"] is True


def test_safe_answer_contains_prudence_and_sources():
    classification = classify_business_query("Combien je suis remboursé pour une couronne dentaire ?")
    context = "[Source: notice-sante.pdf]\nLe remboursement dépend du tableau de garanties."
    answer = build_safe_business_answer("question", classification, context)

    assert "prudence" in answer.lower()
    assert "[Source: notice-sante.pdf]" in answer
    assert "conseiller" in answer.lower() or "validation" in answer.lower()


def test_grounding_detects_risky_uncited_promises():
    evaluation = evaluate_groundedness("Vous êtes remboursé à 100%.", "[Source: contrat.pdf]\nTexte")

    assert evaluation.risky_claim_detected is True
    assert evaluation.missing_citations is True
    assert evaluation.score < 0.5
