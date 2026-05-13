from __future__ import annotations

import pytest

from src.domain.golden_scenarios import evaluate_golden_dataset, list_golden_scenarios
from src.domain.safety_gate import evaluate_safety_gate
from src.domain.enterprise_orchestrator import SofiaAudience, build_sofia_e2e_decision
from src.integrations.akio.mapper import map_akio_event_to_canonical
from src.integrations.akio.webhook_handler import handle_akio_event
from src.integrations.arthus.access_service import MockArthusAccessService, build_requests_from_lookup_plan
from src.integrations.arthus.contracts import build_operation_contract, reject_free_sql


def test_akio_mapper_canonicalizes_and_hashes_pii_metadata():
    canonical = map_akio_event_to_canonical(
        {
            "id": "AKIO-1",
            "channel": "appel",
            "caller_reference": "+33601020304",
            "text": "Je suis énervé pour mon remboursement optique dossier ABC12345",
            "metadata": {"phone": "+33601020304", "queue": "sante", "ignored": "raw"},
        }
    )

    assert canonical.channel == "voice"
    assert canonical.customer_ref and canonical.customer_ref.startswith("customer_")
    assert "phone_hash" in canonical.metadata
    assert "phone" not in canonical.metadata
    assert canonical.metadata["queue"] == "sante"


def test_akio_webhook_preview_returns_cards_and_commands_without_trusting_arthus_facts():
    result = handle_akio_event(
        {
            "interaction_id": "AKIO-2",
            "channel": "chat",
            "customer_ref": "cust_abc",
            "transcript": "On m'a refusé mon remboursement, c'est inadmissible.",
            "arthus_facts": [{"name": "claim_status", "value": "paid", "source_object": "claim"}],
        },
        audience=SofiaAudience.ADVISOR,
    )

    decision = result["decision"]
    assert result["canonical_interaction"]["interaction_id"] == "AKIO-2"
    assert decision["advisor_context"]["arthus_facts"] == []
    command_names = {cmd["command"] for cmd in result["akio_commands"]}
    assert "display_advisor_cards" in command_names
    assert "create_human_review_task" in command_names


def test_arthus_contract_rejects_free_sql_and_exposes_plsql_shape():
    with pytest.raises(ValueError):
        reject_free_sql("SELECT * FROM ADHERENT")

    contract = build_operation_contract("claim", {"external_customer_ref": "cust_1", "claim_id": "ABC12345"}, "check claim")
    assert contract["free_sql_allowed"] is False
    assert contract["package_name"] == "PKG_SOFIA_AI"
    assert contract["procedure_name"] == "GET_CLAIM_STATUS"
    assert contract["call_shape"]["sql_text"] is None
    assert contract["missing_identifiers"] == []


def test_mock_arthus_access_service_enforces_missing_identifiers():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "interaction_id": "AKIO-3",
                "channel": "voice",
                "external_customer_ref": "cust_3",
                "transcript": "Je veux le statut du remboursement dossier ABC12345.",
            }
        },
        audience=SofiaAudience.ADVISOR,
    ).to_dict()
    plan = decision["advisor_context"]["arthus_lookup_plan"]
    requests = build_requests_from_lookup_plan(plan, interaction_id="AKIO-3", actor_id="advisor_1")
    assert requests
    facts = MockArthusAccessService().execute(requests[0])
    assert facts
    assert facts[0].provenance == "trusted_arthus_adapter"


def test_safety_gate_blocks_customer_send_when_arthus_missing():
    decision = build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "interaction_id": "AKIO-4",
                "channel": "voice",
                "external_customer_ref": "cust_4",
                "transcript": "Combien vous remboursez pour mes lunettes ?",
            }
        },
        audience=SofiaAudience.ADVISOR,
    ).to_dict()

    safety = evaluate_safety_gate(decision).to_dict()
    assert safety["customer_send_allowed"] is False
    assert safety["status"] in {"advisor_only", "human_review_required"}
    assert "execute_arthus_allowed_operations" in safety["required_controls"]


def test_golden_dataset_has_20_passing_pilot_scenarios():
    scenarios = list_golden_scenarios()
    report = evaluate_golden_dataset()
    assert len(scenarios) == 20
    assert report["failed"] == 0
    assert report["pass_rate"] == 1.0
