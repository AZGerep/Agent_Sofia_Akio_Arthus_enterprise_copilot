from __future__ import annotations

import json
import os
from pathlib import Path
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.enterprise_workflow import router as enterprise_router
from src.api.health import router as health_router
from src.domain.access_policy import can_access_decision
from src.domain.cache_policy import evaluate_cache_policy
from src.domain.enterprise_orchestrator import SofiaAudience, build_sofia_e2e_decision
from src.infrastructure.audit_store import HashChainAuditStore
from src.infrastructure.azure_openai_factory import azure_openai_auth_plan
from src.utils.config import reset_settings_cache
from src.utils.enterprise_store import EnterpriseDecisionStore, reset_enterprise_decision_store_for_tests
from src.utils.security import AuthContext
from scripts.build_release_artifact import build as build_release


def _decision_with_pii() -> dict:
    return build_sofia_e2e_decision(
        {
            "akio_interaction": {
                "id": "CHAT-PII-1",
                "channel": "chat",
                "external_customer_ref": "adh-opaque-42",
                "transcript": "Bonjour, mon dossier ABCD-12345 est lié au 06 00 00 00 00 et test@example.com",
                "metadata": {"queue": "sante", "phone": "+33600000000"},
            }
        },
        audience=SofiaAudience.ADVISOR,
    ).to_dict()


def test_persisted_decision_is_redacted_and_access_scoped(tmp_path):
    store = EnterpriseDecisionStore(tmp_path)
    ref = store.save_decision(_decision_with_pii(), created_by="advisor-1", tenant_id="gerep")

    raw = (tmp_path / "enterprise" / "decisions.jsonl").read_text(encoding="utf-8")
    assert "ABCD-12345" not in raw
    assert "06 00 00 00 00" not in raw
    assert "test@example.com" not in raw
    assert "access_scope" in raw
    stored = store.get_decision(ref.decision_id)
    assert stored["access_scope"]["tenant_id"] == "gerep"
    assert stored["privacy"]["persistence_profile"] == "minimized_redacted_hash_only"


def test_audit_hash_chain_detects_tamper(tmp_path):
    audit = HashChainAuditStore(tmp_path / "audit.jsonl")
    audit.append_event(event_type="decision_created", decision_id="D1", actor_subject="advisor", payload={"message": "ok"})
    audit.append_event(event_type="human_review_decided", decision_id="D1", actor_subject="supervisor", payload={"decision": "reject"})
    assert audit.verify_chain().valid is True

    text = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    (tmp_path / "audit.jsonl").write_text(text.replace("reject", "approve"), encoding="utf-8")
    verification = audit.verify_chain()
    assert verification.valid is False
    assert verification.errors


def test_human_review_reviewer_id_payload_is_rejected_and_lifecycle_blocks_replay(tmp_path):
    reset_enterprise_decision_store_for_tests(tmp_path)
    app = FastAPI()
    app.include_router(enterprise_router, prefix="/api")
    client = TestClient(app)

    created = client.post(
        "/api/sofia-enterprise/decision",
        json={
            "audience": "advisor",
            "akio_interaction": {
                "id": "CHAT-REVIEW-1",
                "channel": "chat",
                "transcript": "Je conteste le refus de remboursement dossier ABCD-12345.",
            },
        },
    )
    assert created.status_code == 200
    decision = created.json()

    forged = client.post(
        "/api/sofia-enterprise/human-review/decision",
        json={
            "decision_id": decision["decision_id"],
            "ticket_id": decision["human_review"]["ticket_id"],
            "decision": "reject",
            "reviewer_id": "forged-client-value",
        },
    )
    assert forged.status_code == 422

    first = client.post(
        "/api/sofia-enterprise/human-review/decision",
        json={
            "decision_id": decision["decision_id"],
            "ticket_id": decision["human_review"]["ticket_id"],
            "decision": "reject",
            "reason": "Cas contesté, rejet de la proposition Sofia.",
        },
    )
    assert first.status_code == 200
    replay = client.post(
        "/api/sofia-enterprise/human-review/decision",
        json={
            "decision_id": decision["decision_id"],
            "ticket_id": decision["human_review"]["ticket_id"],
            "decision": "reject",
        },
    )
    assert replay.status_code == 400
    assert "already_terminal" in replay.json()["detail"]


def test_business_rbac_blocks_wrong_queue():
    decision = {
        "decision_id": "D1",
        "access_scope": {
            "tenant_id": "gerep",
            "owner_subject_hash": "subject_other",
            "allowed_queues": ["sante"],
            "business_domain": "health",
        },
    }
    allowed = AuthContext(subject="advisor-a", roles=("advisor",), tenant_id="gerep", raw_claims={"queues": ["sante"]})
    denied = AuthContext(subject="advisor-b", roles=("advisor",), tenant_id="gerep", raw_claims={"queues": ["retraite"]})
    assert can_access_decision(allowed, decision) is True
    assert can_access_decision(denied, decision) is False


def test_cache_policy_blocks_personalized_reimbursement_and_allows_generic_faq():
    blocked = evaluate_cache_policy(
        "Quel est le statut de mon remboursement dossier ABCD-12345 ?",
        audience="advisor_education",
        intent="claim_status",
        risk_level="low",
    )
    assert blocked.allowed is False
    assert "risky_intent" in blocked.reasons or "risky_term" in blocked.reasons

    allowed = evaluate_cache_policy(
        "Comment fonctionne une garantie optique de manière générale ?",
        audience="advisor_education",
        intent="general_faq",
        risk_level="low",
        grounding_score=0.9,
    )
    assert allowed.allowed is True
    assert allowed.cache_key and allowed.cache_key.startswith("sofia_cache:")


def test_managed_identity_openai_plan_without_api_key(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("USE_MANAGED_IDENTITY_FOR_AZURE_OPENAI", "true")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://sofia.openai.azure.com")
    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    reset_settings_cache()
    try:
        plan = azure_openai_auth_plan()
        assert plan.ready is True
        assert plan.mode == "managed_identity"
    finally:
        reset_settings_cache()


def test_readiness_is_honest_about_out_of_scope_connectors(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("SOFIA_REAL_AKIO_CONNECTOR_READY", raising=False)
    monkeypatch.delenv("SOFIA_REAL_ARTHUS_CONNECTOR_READY", raising=False)
    reset_settings_cache()
    app = FastAPI()
    app.include_router(health_router)
    client = TestClient(app)
    try:
        response = client.get("/health/readiness")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "not_prod_ready"
        assert "real_akio_connector_missing_or_not_validated" in body["prod_blockers"]
        assert body["core_ready"] is True
    finally:
        reset_settings_cache()


def test_release_artifact_is_clean(tmp_path):
    output = tmp_path / "release.zip"
    result = build_release(output, Path.cwd())
    assert output.exists()
    assert result["file_count"] > 0
    with ZipFile(output) as zf:
        names = zf.namelist()
        assert "RELEASE_MANIFEST.json" in names
        assert "SHA256SUMS.txt" in names
        assert not any("__pycache__" in name for name in names)
        assert not any(name.endswith(".pyc") for name in names)
        assert ".coverage" not in names
        assert "coverage.xml" not in names
        assert ".env" not in names
