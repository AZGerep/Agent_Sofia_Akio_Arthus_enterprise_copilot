"""Business-scoped access policy for Sofia decisions.

Knowing a decision_id is never enough. Access is constrained by tenant, role,
Akio queue, business domain and ownership.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.domain.privacy_redaction import hmac_ref
from src.utils.security import AuthContext


@dataclass(frozen=True)
class DecisionScope:
    tenant_id: str
    owner_subject_hash: str | None
    akio_queue: str | None
    business_domain: str | None
    customer_ref_hash: str | None
    allowed_roles: tuple[str, ...]
    allowed_queues: tuple[str, ...]
    assigned_team: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "owner_subject_hash": self.owner_subject_hash,
            "akio_queue": self.akio_queue,
            "business_domain": self.business_domain,
            "customer_ref_hash": self.customer_ref_hash,
            "allowed_roles": list(self.allowed_roles),
            "allowed_queues": list(self.allowed_queues),
            "assigned_team": self.assigned_team,
        }


def build_scope_for_decision(decision: dict[str, Any], *, owner_subject: str, tenant_id: str | None = None) -> DecisionScope:
    advisor_context = decision.get("advisor_context") if isinstance(decision.get("advisor_context"), dict) else {}
    interaction = advisor_context.get("interaction") if isinstance(advisor_context.get("interaction"), dict) else {}
    metadata = interaction.get("metadata") if isinstance(interaction.get("metadata"), dict) else {}
    classification = advisor_context.get("classification") if isinstance(advisor_context.get("classification"), dict) else {}
    route = classification.get("route") or classification.get("business_route")
    queue = metadata.get("queue") or classification.get("queue")
    if not queue and route:
        queue = str(route)
    customer_ref = interaction.get("external_customer_ref") or interaction.get("customer_ref") or interaction.get("id")
    allowed_roles = ("advisor", "backoffice", "supervisor", "admin", "ops", "quality")
    allowed_queues = tuple(dict.fromkeys([str(item) for item in [queue, route] if item]))
    team = f"backoffice_{route}" if route else None
    return DecisionScope(
        tenant_id=tenant_id or "default",
        owner_subject_hash=hmac_ref(owner_subject, prefix="subject"),
        akio_queue=str(queue) if queue else None,
        business_domain=str(route) if route else None,
        customer_ref_hash=hmac_ref(customer_ref, prefix="customer") if customer_ref else None,
        allowed_roles=allowed_roles,
        allowed_queues=allowed_queues,
        assigned_team=team,
    )


def _claims_list(auth: AuthContext, *names: str) -> set[str]:
    claims = auth.raw_claims or {}
    values: set[str] = set()
    for name in names:
        raw = claims.get(name)
        if isinstance(raw, str):
            values.update(item.strip() for item in raw.replace(";", ",").split(",") if item.strip())
        elif isinstance(raw, (list, tuple, set)):
            values.update(str(item) for item in raw if item)
    return values


def can_access_decision(auth: AuthContext, decision: dict[str, Any], *, action: str = "read") -> bool:
    scope_payload = decision.get("access_scope") if isinstance(decision.get("access_scope"), dict) else {}
    tenant = scope_payload.get("tenant_id") or "default"
    if auth.tenant_id and tenant not in {auth.tenant_id, "default"} and "global_admin" not in auth.roles:
        return False
    if "admin" in auth.roles or "global_admin" in auth.roles:
        return True
    if action == "metadata" and "ops" in auth.roles:
        return True
    owner_hash = scope_payload.get("owner_subject_hash")
    if owner_hash and owner_hash == hmac_ref(auth.subject, prefix="subject"):
        return True
    user_queues = _claims_list(auth, "akio_queues", "queues", "queue")
    allowed_queues = set(scope_payload.get("allowed_queues") or [])
    user_domains = _claims_list(auth, "business_domains", "domains", "domain")
    domain = scope_payload.get("business_domain")
    if "advisor" in auth.roles and allowed_queues and user_queues.intersection(allowed_queues):
        return True
    if "backoffice" in auth.roles and domain and domain in user_domains:
        return True
    if "supervisor" in auth.roles and (user_queues.intersection(allowed_queues) or (domain and domain in user_domains)):
        return True
    if "quality" in auth.roles and action in {"quality", "metadata"}:
        return True
    return False


def filter_decision_for_auth(auth: AuthContext, decision: dict[str, Any]) -> dict[str, Any]:
    if can_access_decision(auth, decision, action="read"):
        return decision
    if can_access_decision(auth, decision, action="metadata"):
        return {
            "decision_id": decision.get("decision_id"),
            "audience": decision.get("audience"),
            "access_scope": decision.get("access_scope"),
            "workflow_quality": decision.get("workflow_quality"),
            "server_store": decision.get("server_store"),
        }
    raise PermissionError("decision_scope_forbidden")
