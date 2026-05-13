"""Enterprise-grade Sofia workflow API.

Public clients may submit Akio interaction payloads only. Arthus facts are not a
public input: they must come from a future trusted server-side Arthus adapter.
Human review also references a stored decision instead of echoing a full mutable
decision body back to the API.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Security, status
from pydantic import BaseModel, ConfigDict, Field

from src.domain.enterprise_orchestrator import (
    HumanDecision,
    SOFIA_E2E_PLAYBOOKS,
    SofiaAudience,
    apply_human_review_decision_to_stored_decision,
    build_sofia_e2e_decision,
)
from src.domain.access_policy import can_access_decision, filter_decision_for_auth
from src.domain.product_quality import build_advisor_action_plan, evaluate_decision_quality, get_recommended_feature_roadmap
from src.domain.safety_gate import evaluate_safety_gate
from src.domain.golden_scenarios import list_golden_scenarios, evaluate_golden_dataset
from src.utils.enterprise_store import DecisionNotFoundError, get_enterprise_decision_store
from src.utils.security import AuthContext, require_auth

router = APIRouter(prefix="/sofia-enterprise", tags=["Sofia Enterprise Workflow"])


class SofiaE2ERequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience: SofiaAudience = Field(default=SofiaAudience.ADVISOR)
    akio_interaction: dict[str, Any] = Field(..., description="Akio canonical or raw webhook payload")


class SofiaE2EResponse(BaseModel):
    decision_id: str
    audience: str
    advisor_context: dict[str, Any]
    oracle_operation_contracts: list[dict[str, Any]]
    advisor_cockpit: dict[str, Any]
    customer_response_control: dict[str, Any]
    human_review: dict[str, Any]
    akio_commands: list[dict[str, Any]]
    audit: dict[str, Any]
    truth_boundaries: dict[str, str]
    production_readiness: dict[str, Any]
    workflow_quality: dict[str, Any]
    advisor_action_plan: dict[str, Any]
    safety_gate: dict[str, Any] | None = None
    server_store: dict[str, Any] | None = None


class HumanReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_id: str = Field(..., min_length=8, max_length=128)
    ticket_id: str = Field(..., min_length=8, max_length=128)
    decision: HumanDecision
    edited_response: str | None = Field(default=None, max_length=5000)
    reason: str = Field(default="", max_length=1000)


@router.post("/decision", response_model=SofiaE2EResponse)
async def create_enterprise_decision(request: SofiaE2ERequest, auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("advisor", "backoffice", "admin", "ai_operator", "ops")) and request.audience != SofiaAudience.CONSUMER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="advisor_or_backoffice_role_required")

    decision = build_sofia_e2e_decision(
        {"akio_interaction": request.akio_interaction},
        audience=request.audience,
        trust_arthus_facts=False,
    ).to_dict()
    decision["safety_gate"] = evaluate_safety_gate(decision).to_dict()
    stored_ref = get_enterprise_decision_store().save_decision(decision, created_by=auth.subject, tenant_id=auth.tenant_id)
    decision["server_store"] = {
        "decision_id": stored_ref.decision_id,
        "review_ticket_id": stored_ref.review_ticket_id,
        "audit_event_id": stored_ref.audit_event_id,
        "human_review_requires_server_reference": True,
    }
    return decision


@router.post("/human-review/decision")
async def decide_human_review(request: HumanReviewDecisionRequest, auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("advisor", "backoffice", "supervisor", "admin", "ops")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="human_review_role_required")
    store = get_enterprise_decision_store()
    try:
        stored_decision = store.get_decision(request.decision_id)
        if not can_access_decision(auth, stored_decision, action="review"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="decision_scope_forbidden")
        outcome = apply_human_review_decision_to_stored_decision(
            stored_decision,
            ticket_id=request.ticket_id,
            human_decision=request.decision,
            reviewer_id=auth.subject,
            edited_response=request.edited_response,
            reason=request.reason,
        )
        return store.add_review_event(request.decision_id, outcome, actor_subject=auth.subject)
    except DecisionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="decision_not_found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/decisions/{decision_id}")
async def get_stored_decision(decision_id: str, auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("advisor", "backoffice", "supervisor", "admin", "ops")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="decision_read_role_required")
    try:
        decision = get_enterprise_decision_store().get_decision(decision_id)
        return filter_decision_for_auth(auth, decision)
    except DecisionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="decision_not_found") from exc




@router.get("/decisions/{decision_id}/quality")
async def get_decision_quality(decision_id: str, auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("advisor", "backoffice", "supervisor", "admin", "ops", "quality")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="decision_quality_role_required")
    try:
        decision = get_enterprise_decision_store().get_decision(decision_id)
        if not can_access_decision(auth, decision, action="quality"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="decision_scope_forbidden")
    except DecisionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="decision_not_found") from exc
    return {
        "decision_id": decision_id,
        "workflow_quality": evaluate_decision_quality(decision).to_dict(),
        "advisor_action_plan": build_advisor_action_plan(decision).to_dict(),
        "safety_gate": evaluate_safety_gate(decision).to_dict(),
    }


@router.get("/decisions/{decision_id}/safety-gate")
async def get_decision_safety_gate(decision_id: str, auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("advisor", "backoffice", "supervisor", "admin", "ops", "quality")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="decision_safety_role_required")
    try:
        decision = get_enterprise_decision_store().get_decision(decision_id)
        if not can_access_decision(auth, decision, action="quality"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="decision_scope_forbidden")
    except DecisionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="decision_not_found") from exc
    return {"decision_id": decision_id, "safety_gate": evaluate_safety_gate(decision).to_dict()}


@router.get("/golden-scenarios")
async def get_golden_scenarios(auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("advisor", "backoffice", "supervisor", "admin", "ops", "quality", "ai_operator")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="golden_dataset_role_required")
    return {"scenario_count": len(list_golden_scenarios()), "scenarios": list_golden_scenarios()}


@router.get("/golden-scenarios/evaluate")
async def evaluate_golden_scenarios(auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("supervisor", "admin", "ops", "quality", "ai_operator")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="golden_dataset_eval_role_required")
    return evaluate_golden_dataset()


@router.get("/feature-roadmap")
async def get_sofia_feature_roadmap(auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("advisor", "backoffice", "supervisor", "admin", "ops", "quality", "ai_operator")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="feature_roadmap_role_required")
    return {
        "north_star": "Sofia rend le conseiller plus rapide, plus fiable, plus empathique et moins risqué.",
        "features": get_recommended_feature_roadmap(),
    }

@router.get("/audit/verify")
async def verify_sofia_audit_chain(auth: AuthContext = Security(require_auth)):
    if not auth.has_role(("admin", "ops", "quality")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="audit_verify_role_required")
    return get_enterprise_decision_store().verify_audit_chain()


@router.get("/playbooks")
async def list_sofia_e2e_playbooks(auth: AuthContext = Security(require_auth)):
    return {
        "north_star": "Akio capte l'interaction. Arthus confirme la vérité. Sofia comprend, conseille, sécurise et trace. L'humain valide dès que le risque augmente.",
        "playbooks": SOFIA_E2E_PLAYBOOKS,
        "non_negotiables": [
            "No public client-submitted Arthus facts.",
            "No LLM-to-SQL against Oracle.",
            "No personalized customer answer without Arthus verification when a claim, amount or individual status is involved.",
            "No sensitive case without server-side human review reference.",
            "No raw PII persisted in Sofia decision logs.",
        ],
    }
