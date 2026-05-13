"""Trusted server-side Arthus access service contract.

This module is connector-free by default. It defines how a future Oracle adapter
must behave and provides a deterministic mock for tests/pilot demos.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

from src.domain.akio_arthus_context import ArthusFact, ArthusObjectType, ArthusLookupPlan, normalize_arthus_facts
from src.integrations.arthus.contracts import ARTHUS_ALLOWED_OPERATIONS, build_operation_contract, operation_id_for_object_type, reject_free_sql


@dataclass(frozen=True)
class ArthusAccessRequest:
    operation_id: str
    identifiers: dict[str, str]
    purpose: str
    interaction_id: str
    actor_id: str | None = None
    request_id: str | None = None

    def to_contract(self) -> dict[str, Any]:
        for value in self.identifiers.values():
            reject_free_sql(str(value))
        operation = ARTHUS_ALLOWED_OPERATIONS[self.operation_id]
        missing = [key for key in operation.required_identifiers if key not in self.identifiers]
        return {
            **operation.to_dict(),
            "identifiers_present": sorted(self.identifiers.keys()),
            "missing_identifiers": missing,
            "interaction_id": self.interaction_id,
            "actor_id_present": bool(self.actor_id),
            "request_id": self.request_id,
        }


class ArthusAccessService(Protocol):
    def execute(self, request: ArthusAccessRequest) -> list[ArthusFact]:
        """Execute one trusted allow-listed Arthus request."""


@dataclass
class MockArthusAccessService:
    """Deterministic Arthus mock for non-production tests and demos.

    The mock still enforces the allow-list and missing-identifier checks so it
    cannot hide a bad integration contract.
    """

    fixtures: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def execute(self, request: ArthusAccessRequest) -> list[ArthusFact]:
        contract = request.to_contract()
        if contract["missing_identifiers"]:
            return []
        raw = self.fixtures.get(request.operation_id)
        if raw is None:
            raw = [
                {
                    "name": "customer_safe_message",
                    "value": "Information Arthus simulée disponible uniquement pour pilote; vérifier le connecteur réel avant production.",
                    "source_object": ARTHUS_ALLOWED_OPERATIONS[request.operation_id].object_type,
                    "confidence": 0.75,
                    "last_verified_at": datetime.now(timezone.utc).isoformat(),
                    "verification_signature": f"mock:{request.operation_id}:{request.interaction_id}",
                }
            ]
        return normalize_arthus_facts(raw, trusted_source=True)


def build_requests_from_lookup_plan(
    lookup_plan: ArthusLookupPlan | dict[str, Any],
    *,
    interaction_id: str,
    actor_id: str | None = None,
    request_id: str | None = None,
) -> list[ArthusAccessRequest]:
    if hasattr(lookup_plan, "to_dict"):
        plan = lookup_plan.to_dict()  # type: ignore[assignment]
    else:
        plan = lookup_plan if isinstance(lookup_plan, dict) else {}
    operations = plan.get("operations") if isinstance(plan.get("operations"), list) else []
    requests: list[ArthusAccessRequest] = []
    for operation in operations:
        if not isinstance(operation, dict):
            continue
        object_type = str(operation.get("object_type") or "member")
        operation_id = operation_id_for_object_type(object_type)
        identifiers = {str(k): str(v) for k, v in (operation.get("identifiers") or {}).items() if v}
        contract = build_operation_contract(object_type, identifiers, str(operation.get("purpose") or ""))
        requests.append(
            ArthusAccessRequest(
                operation_id=str(contract["operation_id"]),
                identifiers=identifiers,
                purpose=str(operation.get("purpose") or contract["purpose"]),
                interaction_id=interaction_id,
                actor_id=actor_id,
                request_id=request_id,
            )
        )
    return requests
