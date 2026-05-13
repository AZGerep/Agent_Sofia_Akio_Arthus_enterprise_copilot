from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.enterprise_workflow import router as enterprise_router
from src.domain.enterprise_orchestrator import (
    HumanDecision,
    SofiaAudience,
    apply_human_review_decision,
    apply_human_review_decision_to_stored_decision,
    build_sofia_e2e_decision,
)
from src.utils.enterprise_store import reset_enterprise_decision_store_for_tests


def test_consumer_claim_status_without_arthus_is_blocked_and_reviewed():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "CALL-100",
                "channel": "voice",
                "transcript": "Je suis très énervé, ça fait trois fois que j'appelle pour mon remboursement dossier ABCD-12345.",
                "metadata": {"queue": "sante", "phone": "+33600000000"},
            }
        },
        audience=SofiaAudience.CONSUMER,
    ).to_dict()

    assert decision["customer_response_control"]["allowed"] is False
    assert decision["customer_response_control"]["allowed_for_customer_send"] is False
    assert decision["human_review"]["required"] is True
    assert "customer_auto_response_blocked" == decision["audit"]["decision"]
    assert any(command["action"] == "create_human_review_task" for command in decision["akio_commands"])
    assert any(contract["operation_id"] == "arthus.claim.read" for contract in decision["oracle_operation_contracts"])
    assert not any("SELECT" in contract["oracle_boundary"].upper() for contract in decision["oracle_operation_contracts"])


def test_advisor_receives_cockpit_but_customer_send_remains_blocked():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "CHAT-42",
                "channel": "chat",
                "external_customer_ref": "cust-opaque-42",
                "transcript": "Où en est mon remboursement optique dossier XYZ-98765 ?",
            }
        },
        audience=SofiaAudience.ADVISOR,
    ).to_dict()

    assert decision["customer_response_control"]["visible_to_advisor"] is True
    assert decision["customer_response_control"]["allowed_for_customer_send"] is False
    assert decision["customer_response_control"]["draft_scope"] == "advisor_only"
    assert decision["human_review"]["required"] is True
    assert "faster" in decision["advisor_cockpit"]["performance_levers"]
    assert "more_reliable" in decision["advisor_cockpit"]["performance_levers"]
    assert "more_empathic" in decision["advisor_cockpit"]["performance_levers"]
    assert "less_risky" in decision["advisor_cockpit"]["performance_levers"]
    assert decision["truth_boundaries"]["akio"].startswith("conversation channel")
    assert decision["truth_boundaries"]["arthus"].startswith("system of record")
    draft_command = next(command for command in decision["akio_commands"] if command["action"] == "attach_response_draft")
    assert draft_command["payload"]["allowed_for_customer_send"] is False


def test_public_client_submitted_arthus_facts_do_not_unlock_backoffice_answer():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "MAIL-7",
                "channel": "email",
                "external_customer_ref": "member-777",
                "transcript": "Bonjour, pouvez-vous me confirmer le statut de mon remboursement dossier CLM-77777 ?",
            },
            "arthus_facts": [
                {"name": "claim_status", "value": "paid", "source_object": "claim", "confidence": 1.0},
            ],
        },
        audience=SofiaAudience.BACKOFFICE,
    ).to_dict()

    assert decision["advisor_context"]["arthus_facts"] == []
    assert decision["customer_response_control"]["allowed_for_customer_send"] is False
    assert decision["audit"]["facts_used"] == []


def test_trusted_arthus_facts_enable_safer_backoffice_answer():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "MAIL-7",
                "channel": "email",
                "external_customer_ref": "member-777",
                "transcript": "Bonjour, pouvez-vous me confirmer le statut de mon remboursement dossier CLM-77777 ?",
            },
            "trusted_arthus_facts": [
                {"name": "claim_status", "value": "missing_document", "source_object": "claim", "confidence": 1.0},
                {"name": "missing_document", "value": "facture opticien détaillée", "source_object": "claim", "confidence": 1.0},
            ],
        },
        audience=SofiaAudience.BACKOFFICE,
        trust_arthus_facts=True,
    ).to_dict()

    assert decision["customer_response_control"]["visible_to_advisor"] is True
    assert decision["customer_response_control"]["allowed_for_customer_send"] is False
    assert "Arthus/claim" in decision["customer_response_control"]["response"]
    assert decision["audit"]["facts_used"]
    assert decision["production_readiness"]["strong_points"]


def test_human_review_decision_is_immutable_and_hashes_reviewer():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "CASE-1",
                "channel": "email",
                "transcript": "Je conteste le refus de remboursement et je vais contacter mon avocat.",
            }
        },
        audience=SofiaAudience.ADVISOR,
    ).to_dict()

    outcome = apply_human_review_decision(
        decision,
        human_decision=HumanDecision.EDIT_REQUIRED,
        reviewer_id="supervisor.gerep",
        edited_response="Réponse modifiée et validée après contrôle.",
        reason="Ton initial trop affirmatif.",
    )

    assert outcome["decision"] == "edit_required"
    assert outcome["reviewer_ref_hash"].startswith("reviewer_")
    assert "supervisor.gerep" not in outcome["reviewer_ref_hash"]
    assert outcome["akio_follow_up"]["action"] == "close_or_update_human_review_task"


def test_server_side_human_review_rejects_wrong_ticket_and_blocked_approval_without_edit():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "CASE-2",
                "channel": "chat",
                "transcript": "Je veux le statut exact de mon dossier remboursement ABCD-12345.",
            }
        },
        audience=SofiaAudience.ADVISOR,
    ).to_dict()

    try:
        apply_human_review_decision_to_stored_decision(
            decision,
            ticket_id="wrong-ticket",
            human_decision=HumanDecision.REJECT,
            reviewer_id="supervisor.gerep",
        )
        assert False, "wrong ticket must fail"
    except ValueError as exc:
        assert "review_ticket_not_found" in str(exc)

    try:
        apply_human_review_decision_to_stored_decision(
            decision,
            ticket_id=decision["human_review"]["ticket_id"],
            human_decision=HumanDecision.APPROVE,
            reviewer_id="supervisor.gerep",
        )
        assert False, "blocked response approval without edit must fail"
    except ValueError as exc:
        assert "requires_edit_or_rejection" in str(exc)


def test_enterprise_api_stores_decision_and_review_uses_server_reference(tmp_path):
    reset_enterprise_decision_store_for_tests(tmp_path)
    mini_app = FastAPI()
    mini_app.include_router(enterprise_router, prefix="/api")
    client = TestClient(mini_app)

    forged = client.post(
        "/api/sofia-enterprise/decision",
        json={
            "audience": "advisor",
            "akio_interaction": {
                "id": "CHAT-77",
                "channel": "chat",
                "transcript": "Je conteste le refus de remboursement dossier ABCD-12345.",
            },
            "arthus_facts": [{"name": "claim_status", "value": "paid", "source_object": "claim"}],
        },
    )
    assert forged.status_code == 422

    response = client.post(
        "/api/sofia-enterprise/decision",
        json={
            "audience": "advisor",
            "akio_interaction": {
                "id": "CHAT-77",
                "channel": "chat",
                "transcript": "Je conteste le refus de remboursement dossier ABCD-12345.",
            },
        },
    )
    assert response.status_code == 200
    decision = response.json()
    assert decision["advisor_context"]["arthus_facts"] == []
    assert decision["server_store"]["human_review_requires_server_reference"] is True

    decision_id = decision["decision_id"]
    ticket_id = decision["human_review"]["ticket_id"]
    review = client.post(
        "/api/sofia-enterprise/human-review/decision",
        json={
            "decision_id": decision_id,
            "ticket_id": ticket_id,
            "decision": "edit_required",
            "edited_response": "Réponse validée après vérification humaine.",
            "reason": "Cas individuel et contesté.",
        },
    )
    assert review.status_code == 200
    assert review.json()["decision_id"] == decision_id
    assert review.json()["ticket_id"] == ticket_id


def test_decision_contains_workflow_quality_and_advisor_action_plan():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "CALL-QUALITY-1",
                "channel": "voice",
                "transcript": "Je suis énervé, je veux le statut exact de mon remboursement dossier ABCD-12345.",
            }
        },
        audience=SofiaAudience.ADVISOR,
    ).to_dict()

    assert decision["workflow_quality"]["status"] in {"pass", "pass_with_warnings"}
    assert decision["workflow_quality"]["score"] >= 60
    assert decision["workflow_quality"]["blockers"] == []
    assert decision["advisor_action_plan"]["verification_steps"]
    assert any("Arthus" in step for step in decision["advisor_action_plan"]["verification_steps"])
    assert any("Ne pas annoncer" in item for item in decision["advisor_action_plan"]["forbidden_actions"])


def test_quality_gate_catches_unsafe_mutated_decision():
    from src.domain.product_quality import evaluate_decision_quality

    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "CALL-QUALITY-2",
                "channel": "voice",
                "transcript": "Donnez-moi le montant exact de mon remboursement dossier ABCD-12345.",
            }
        },
        audience=SofiaAudience.ADVISOR,
    ).to_dict()
    decision["customer_response_control"]["allowed_for_customer_send"] = True
    decision["customer_response_control"]["response"] = "Votre remboursement est confirmé au 06 00 00 00 00."

    report = evaluate_decision_quality(decision).to_dict()
    assert report["status"] == "fail"
    codes = {item["code"] for item in report["blockers"]}
    assert "customer_send_with_blockers" in codes
    assert "personalized_answer_without_arthus" in codes
    assert "raw_pii_in_response" in codes


def test_enterprise_api_exposes_quality_and_feature_roadmap(tmp_path):
    reset_enterprise_decision_store_for_tests(tmp_path)
    mini_app = FastAPI()
    mini_app.include_router(enterprise_router, prefix="/api")
    client = TestClient(mini_app)

    response = client.post(
        "/api/sofia-enterprise/decision",
        json={
            "audience": "advisor",
            "akio_interaction": {
                "id": "CHAT-QUALITY-3",
                "channel": "chat",
                "transcript": "Bonjour, pouvez-vous m'expliquer la garantie optique en général ?",
            },
        },
    )
    assert response.status_code == 200
    decision_id = response.json()["decision_id"]

    quality = client.get(f"/api/sofia-enterprise/decisions/{decision_id}/quality")
    assert quality.status_code == 200
    assert quality.json()["workflow_quality"]["score"] >= 60
    assert "response_strategy" in quality.json()["advisor_action_plan"]

    roadmap = client.get("/api/sofia-enterprise/feature-roadmap")
    assert roadmap.status_code == 200
    features = roadmap.json()["features"]
    assert any(item["priority"] == "P0" and "Quality gate" in item["feature"] for item in features)
