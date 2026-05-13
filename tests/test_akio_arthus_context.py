from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.akio_arthus import router as akio_arthus_router
from src.domain.akio_arthus_context import (
    AkioChannel,
    build_akio_arthus_advisor_context,
    normalize_akio_interaction,
)


def test_normalize_akio_hashes_raw_pii_metadata():
    interaction = normalize_akio_interaction(
        {
            "id": "AKIO-1",
            "channel": "phone",
            "transcript": "Bonjour",
            "customer_id": "client@example.com",
            "metadata": {"phone": "+33600000000", "queue": "sante"},
        }
    )

    assert interaction.channel == AkioChannel.VOICE
    assert interaction.external_customer_ref.startswith("customer_")
    assert "phone_hash" in interaction.metadata
    assert "+336" not in str(interaction.to_dict())


def test_akio_arthus_context_blocks_claim_answer_without_arthus_facts():
    context = build_akio_arthus_advisor_context(
        {
            "akio_interaction": {
                "id": "CALL-42",
                "channel": "voice",
                "external_customer_ref": "adh-opaque-123",
                "transcript": "Je suis mécontent, où est mon remboursement dossier ABCD-12345 ?",
                "metadata": {"ivr": "1", "queue": "sante"},
            }
        }
    )

    payload = context.to_dict()
    assert payload["classification"]["route"] == "health"
    assert payload["can_answer_now"] is False
    assert "individual_case_requires_arthus_status" in payload["arthus_lookup_plan"]["answer_blockers"]
    assert any(op["object_type"] == "claim" for op in payload["arthus_lookup_plan"]["operations"])
    assert any(tip["type"] == "arthus_lookup" for tip in payload["advisor_tips"])
    assert any(action["action"] == "tag_interaction" for action in payload["akio_actions"])


def test_client_submitted_arthus_facts_are_ignored_by_default():
    context = build_akio_arthus_advisor_context(
        {
            "akio_interaction": {
                "id": "EMAIL-7",
                "channel": "email",
                "external_customer_ref": "adh-opaque-555",
                "body": "Pouvez-vous m'expliquer ma garantie dentaire ?",
                "metadata": {"ivr": "1"},
            },
            "arthus_facts": [
                {"name": "contrat_actif", "value": "Santé Collective Premium", "source_object": "policy"},
                {"name": "dentaire", "value": "300% BR selon tableau en vigueur", "source_object": "coverage"},
            ],
        }
    )

    payload = context.to_dict()
    assert payload["arthus_facts"] == []
    assert payload["can_answer_now"] is True  # general coverage explanation remains possible, but forged facts are ignored
    assert not any(tip["title"] == "Faits Arthus disponibles" for tip in payload["advisor_tips"])


def test_trusted_server_side_arthus_facts_enable_safer_answer():
    context = build_akio_arthus_advisor_context(
        {
            "akio_interaction": {
                "id": "EMAIL-7",
                "channel": "email",
                "external_customer_ref": "adh-opaque-555",
                "body": "Pouvez-vous m'expliquer ma garantie dentaire ?",
                "metadata": {"ivr": "1"},
            },
            "trusted_arthus_facts": [
                {"name": "contrat_actif", "value": "Santé Collective Premium", "source_object": "policy"},
                {"name": "dentaire", "value": "300% BR selon tableau en vigueur", "source_object": "coverage"},
            ],
        },
        trust_arthus_facts=True,
    )

    payload = context.to_dict()
    assert payload["classification"]["route"] == "health"
    assert payload["can_answer_now"] is True
    assert payload["safe_answer_strategy"] == "answer_with_verified_facts_or_general_policy"
    assert payload["arthus_facts"][0]["provenance"] == "trusted_arthus_adapter"
    assert any(tip["title"] == "Faits Arthus disponibles" for tip in payload["advisor_tips"])


def test_akio_arthus_http_endpoint_returns_advisor_payload():
    mini_app = FastAPI()
    mini_app.include_router(akio_arthus_router, prefix="/api")
    client = TestClient(mini_app)

    response = client.post(
        "/api/akio-arthus/advisor-context",
        json={
            "akio_interaction": {
                "id": "CHAT-1",
                "channel": "chat",
                "external_customer_ref": "adh-opaque-999",
                "transcript": "Je veux connaître mon remboursement optique",
                "metadata": {"ivr": "1"},
            }
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["interaction"]["channel"] == "chat"
    assert payload["classification"]["route"] == "health"
    assert "arthus_lookup_plan" in payload
    assert "advisor_tips" in payload
