"""Allow-listed Arthus/Oracle operation contracts.

No caller can provide SQL. Sofia can only request named business operations that
map to the PKG_SOFIA_AI PL/SQL facade.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_FORBIDDEN_SQL_RE = re.compile(r"\b(select|insert|update|delete|merge|drop|alter|truncate|grant|revoke|execute\s+immediate)\b", re.I)


@dataclass(frozen=True)
class ArthusAllowedOperation:
    operation_id: str
    package_name: str
    procedure_name: str
    object_type: str
    required_identifiers: tuple[str, ...]
    safe_output_fields: tuple[str, ...]
    purpose: str
    customer_safe_field: str | None = None
    pii_classification: str = "business_minimized"
    freshness: str = "realtime"

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation_id": self.operation_id,
            "package_name": self.package_name,
            "procedure_name": self.procedure_name,
            "object_type": self.object_type,
            "required_identifiers": list(self.required_identifiers),
            "safe_output_fields": list(self.safe_output_fields),
            "purpose": self.purpose,
            "customer_safe_field": self.customer_safe_field,
            "pii_classification": self.pii_classification,
            "freshness": self.freshness,
            "free_sql_allowed": False,
        }


ARTHUS_ALLOWED_OPERATIONS: dict[str, ArthusAllowedOperation] = {
    "get_member_summary": ArthusAllowedOperation(
        operation_id="get_member_summary",
        package_name="PKG_SOFIA_AI",
        procedure_name="GET_MEMBER_SUMMARY",
        object_type="member",
        required_identifiers=("external_customer_ref",),
        safe_output_fields=("member_ref", "identity_status", "member_status", "enterprise_ref", "last_updated_at"),
        purpose="Identifier l'adhérent avec un résumé minimisé.",
        customer_safe_field="member_status",
    ),
    "get_claim_status": ArthusAllowedOperation(
        operation_id="get_claim_status",
        package_name="PKG_SOFIA_AI",
        procedure_name="GET_CLAIM_STATUS",
        object_type="claim",
        required_identifiers=("external_customer_ref", "claim_id"),
        safe_output_fields=("claim_ref", "claim_status", "safe_status_message", "missing_documents", "last_updated_at"),
        purpose="Contrôler le statut réel du remboursement/dossier.",
        customer_safe_field="safe_status_message",
    ),
    "get_contract_coverage": ArthusAllowedOperation(
        operation_id="get_contract_coverage",
        package_name="PKG_SOFIA_AI",
        procedure_name="GET_CONTRACT_COVERAGE",
        object_type="coverage",
        required_identifiers=("external_customer_ref",),
        safe_output_fields=("contract_ref", "contract_status", "coverage_domain", "coverage_label", "safe_summary", "last_updated_at"),
        purpose="Vérifier la garantie active avant réponse personnalisée.",
        customer_safe_field="safe_summary",
    ),
    "get_required_documents": ArthusAllowedOperation(
        operation_id="get_required_documents",
        package_name="PKG_SOFIA_AI",
        procedure_name="GET_REQUIRED_DOCUMENTS",
        object_type="required_documents",
        required_identifiers=("case_type",),
        safe_output_fields=("case_type", "required_documents", "safe_customer_message", "last_updated_at"),
        purpose="Retourner les documents nécessaires pour un type de dossier.",
        customer_safe_field="safe_customer_message",
    ),
    "get_reimbursement_history": ArthusAllowedOperation(
        operation_id="get_reimbursement_history",
        package_name="PKG_SOFIA_AI",
        procedure_name="GET_REIMBURSEMENT_HISTORY",
        object_type="reimbursement_history",
        required_identifiers=("external_customer_ref",),
        safe_output_fields=("period", "status_summary", "safe_customer_message", "last_updated_at"),
        purpose="Lire un historique résumé sans exposer lignes brutes ni données santé.",
        customer_safe_field="safe_customer_message",
    ),
    "get_case_history": ArthusAllowedOperation(
        operation_id="get_case_history",
        package_name="PKG_SOFIA_AI",
        procedure_name="GET_CASE_HISTORY",
        object_type="case_history",
        required_identifiers=("external_customer_ref",),
        safe_output_fields=("case_ref", "event_type", "safe_event_summary", "event_at"),
        purpose="Lire l'historique dossier avant réclamation/litige.",
        customer_safe_field="safe_event_summary",
    ),
}

_OBJECT_TYPE_TO_OPERATION = {
    "member": "get_member_summary",
    "policy": "get_contract_coverage",
    "coverage": "get_contract_coverage",
    "claim": "get_claim_status",
    "case_history": "get_case_history",
    "retirement_contract": "get_contract_coverage",
    "contribution_summary": "get_reimbursement_history",
    "beneficiary_clause": "get_case_history",
}


def reject_free_sql(value: str) -> None:
    """Raise when a payload appears to contain free SQL."""
    if _FORBIDDEN_SQL_RE.search(value or ""):
        raise ValueError("free_sql_is_forbidden_for_sofia_arthus_access")


def operation_id_for_object_type(object_type: str) -> str:
    return _OBJECT_TYPE_TO_OPERATION.get(object_type, "get_member_summary")


def build_operation_contract(object_type: str, identifiers: dict[str, str] | None = None, purpose: str | None = None) -> dict[str, Any]:
    op = ARTHUS_ALLOWED_OPERATIONS[operation_id_for_object_type(object_type)]
    identifiers = identifiers or {}
    for key, value in identifiers.items():
        reject_free_sql(str(value))
    missing = [key for key in op.required_identifiers if key not in identifiers]
    return {
        **op.to_dict(),
        "purpose_requested_by_sofia": purpose or op.purpose,
        "identifiers_present": sorted(identifiers.keys()),
        "missing_identifiers": missing,
        "call_shape": {
            "type": "plsql_package_call",
            "sql_text": None,
            "bind_variables_required": True,
            "audit_required": True,
        },
    }
