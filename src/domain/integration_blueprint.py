"""Integration blueprint engine for Sofia.

This module is intentionally connector-free. It answers a product/architecture
question before code touches Akio, Arthus, Fabric or Foundry: *where should Sofia
sit in the enterprise landscape and under which control policy?*

A senior production rule: never let the LLM invent the integration topology.
Make the topology explicit, rank it deterministically, expose it via API, then
wire real connectors behind the selected pattern once the governance is accepted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable

from src.domain.business import BusinessClassification, classify_business_query, normalise_text


class IntegrationMaturity(str, Enum):
    """Operational maturity levels for an integration pattern."""

    DEMO = "demo"
    STAGING = "staging"
    PRODUCTION = "production"


class IntegrationRisk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True)
class IntegrationPattern:
    """A production integration pattern for Sofia.

    The wording is deliberately operational, not marketing. Each pattern states
    how Sofia is embedded, what it is allowed to do, and how it must fail.
    """

    pattern_id: str
    name: str
    purpose: str
    embedding_mode: str
    primary_consumers: tuple[str, ...]
    trigger: str
    sync_mode: str
    data_direction: str
    write_policy: str
    human_gate: str
    minimum_maturity: IntegrationMaturity
    risk: IntegrationRisk
    required_capabilities: tuple[str, ...]
    security_controls: tuple[str, ...]
    failure_mode: str
    first_milestone: str
    no_go_if: tuple[str, ...] = field(default_factory=tuple)
    connector_boundary: tuple[str, ...] = field(default_factory=tuple)
    tags: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self, *, score: float | None = None, reasons: Iterable[str] = ()) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "pattern_id": self.pattern_id,
            "name": self.name,
            "purpose": self.purpose,
            "embedding_mode": self.embedding_mode,
            "primary_consumers": list(self.primary_consumers),
            "trigger": self.trigger,
            "sync_mode": self.sync_mode,
            "data_direction": self.data_direction,
            "write_policy": self.write_policy,
            "human_gate": self.human_gate,
            "minimum_maturity": self.minimum_maturity.value,
            "risk": self.risk.value,
            "required_capabilities": list(self.required_capabilities),
            "security_controls": list(self.security_controls),
            "failure_mode": self.failure_mode,
            "first_milestone": self.first_milestone,
            "no_go_if": list(self.no_go_if),
            "connector_boundary": list(self.connector_boundary),
            "tags": list(self.tags),
        }
        if score is not None:
            payload["fit_score"] = round(score, 3)
            payload["fit_reasons"] = list(reasons)
        return payload


PATTERN_CATALOG: tuple[IntegrationPattern, ...] = (
    IntegrationPattern(
        pattern_id="api_gateway_chat",
        name="Sofia comme API métier synchrone",
        purpose="Exposer /chat, SSE et WebSocket à un portail assuré, conseiller ou back-office sans accès direct aux SI.",
        embedding_mode="FastAPI service behind APIM/App Gateway; Sofia remains the controlled business brain.",
        primary_consumers=("portail assuré", "portail conseiller", "back-office web"),
        trigger="Question utilisateur ou demande de synthèse depuis une UI.",
        sync_mode="synchronous_request_response",
        data_direction="inbound_query_outbound_answer",
        write_policy="read_only_until_connector_policy_exists",
        human_gate="required_for_individual_case_or_exact_benefit",
        minimum_maturity=IntegrationMaturity.STAGING,
        risk=IntegrationRisk.MEDIUM,
        required_capabilities=("auth", "rate_limit", "business_classification", "rag_grounding", "audit_log"),
        security_controls=("Entra/API key", "PII hashing", "CORS allowlist", "correlation id", "no raw system errors"),
        failure_mode="return_safe_handoff_message",
        first_milestone="Expose /chat to a private internal UI with read-only responses and citations.",
        connector_boundary=("Akio", "Arthus", "Azure AI Search"),
        tags=("api", "portal", "chat", "first_safe_step"),
    ),
    IntegrationPattern(
        pattern_id="akio_agent_assist_sidecar",
        name="Sofia en copilote agent dans l’omnicanal",
        purpose="Assister le conseiller pendant un appel, mail ou chat: résumé, intention, réponse proposée, prochaine action.",
        embedding_mode="Sidecar panel inside the omnichannel workspace; Sofia drafts but does not send or update records alone.",
        primary_consumers=("conseiller front-office", "superviseur relation client"),
        trigger="Conversation Akio active, fin d’appel, nouveau mail ou chat entrant.",
        sync_mode="streaming_or_near_realtime",
        data_direction="transcript_in_draft_and_handoff_out",
        write_policy="draft_only",
        human_gate="advisor_must_accept_before_send_or_case_update",
        minimum_maturity=IntegrationMaturity.STAGING,
        risk=IntegrationRisk.HIGH,
        required_capabilities=("conversation_memory", "summarization", "intent_routing", "response_guardrails", "review_queue"),
        security_controls=("role based access", "transcript minimization", "masked PII logs", "supervisor review for complaints"),
        failure_mode="show_no_suggestion_and_request_manual_handling",
        first_milestone="Embed Sofia as read-only recommendation panel for one queue: Santé FAQ or Prévoyance FAQ.",
        no_go_if=("no human acceptance workflow", "no transcript retention policy"),
        connector_boundary=("Akio"),
        tags=("akio", "omnichannel", "agent_assist", "human_in_loop"),
    ),
    IntegrationPattern(
        pattern_id="rag_contract_qa_service",
        name="Sofia comme service de Q/R documentaire contractuelle",
        purpose="Centraliser les réponses sur notices, garanties, tableaux de couverture et procédures avec citations vérifiables.",
        embedding_mode="RAG authority service callable by UI, batch jobs or other agents; hybrid search first, model second.",
        primary_consumers=("back-office", "conseillers", "autres agents IA"),
        trigger="Question documentaire ou recherche de garantie.",
        sync_mode="synchronous_request_response",
        data_direction="query_in_grounded_answer_out",
        write_policy="read_only",
        human_gate="required_when_sources_missing_or_low_groundedness",
        minimum_maturity=IntegrationMaturity.STAGING,
        risk=IntegrationRisk.MEDIUM,
        required_capabilities=("document_ingestion", "chunking", "hybrid_search", "reranking", "citation_check", "groundedness_score"),
        security_controls=("document ACL propagation", "source citations", "index freshness audit", "no answer without source for contractual facts"),
        failure_mode="answer_with_insufficient_source_warning_or_escalate",
        first_milestone="Index 20 representative notices and validate answer/citation quality on a golden dataset.",
        connector_boundary=("Azure AI Search", "SharePoint", "OneLake"),
        tags=("rag", "documents", "azure_ai_search", "grounding"),
    ),
    IntegrationPattern(
        pattern_id="human_review_queue",
        name="Sofia comme triage + file de validation humaine",
        purpose="Transformer une demande sensible en dossier de revue: résumé, risque, pièces utiles, file cible.",
        embedding_mode="Workflow gate between Sofia and any action business-impacting.",
        primary_consumers=("back-office", "réclamations", "DPO", "experts métier"),
        trigger="Litige, montant exact, dossier individuel, santé sensible, conseil financier ou demande de modification.",
        sync_mode="asynchronous_case_review",
        data_direction="classified_case_to_review_queue",
        write_policy="no_write_without_approval",
        human_gate="mandatory",
        minimum_maturity=IntegrationMaturity.DEMO,
        risk=IntegrationRisk.LOW,
        required_capabilities=("business_classification", "risk_flags", "review_api", "audit_log", "feedback_labels"),
        security_controls=("least privilege", "PII masking", "reviewer roles", "immutable decision trace"),
        failure_mode="create_manual_review_task_or_show_handoff_instruction",
        first_milestone="Route all sensitive Sofia responses to /api/review before any connector write exists.",
        tags=("human_in_loop", "compliance", "review", "safety"),
    ),
    IntegrationPattern(
        pattern_id="workflow_orchestrator",
        name="Sofia comme orchestrateur LangGraph d’actions métier",
        purpose="Coordonner recherche, raisonnement, outils et actions contrôlées dans un graphe durable.",
        embedding_mode="LangGraph supervisor with checkpoints, interrupts before tools, deterministic business gates before LLM.",
        primary_consumers=("applications internes", "agents spécialisés", "ops automation"),
        trigger="Demande nécessitant plusieurs étapes: rechercher, vérifier, simuler, préparer une action.",
        sync_mode="durable_multi_step_run",
        data_direction="bidirectional_through_approved_tools",
        write_policy="policy_based_tools_with_interrupts",
        human_gate="interrupt_before_sensitive_tools",
        minimum_maturity=IntegrationMaturity.PRODUCTION,
        risk=IntegrationRisk.HIGH,
        required_capabilities=("checkpointing", "idempotency", "tool_policy", "state_replay", "compensation_strategy"),
        security_controls=("tool allowlist", "per-tool RBAC", "approval tokens", "idempotency keys", "full trace"),
        failure_mode="resume_from_checkpoint_or_compensate",
        first_milestone="Add one approved read-only tool, then one draft-only action with mandatory approval.",
        no_go_if=("no checkpoint storage", "no approval UX", "no idempotency for writes"),
        connector_boundary=("Akio", "Arthus", "Fabric", "Logic Apps"),
        tags=("langgraph", "orchestration", "tools", "production_only"),
    ),
    IntegrationPattern(
        pattern_id="mcp_tool_resource_server",
        name="Sofia comme serveur MCP de tools/resources/prompts",
        purpose="Permettre à des clients agents approuvés de découvrir les prompts, ressources et outils Sofia de façon standardisée.",
        embedding_mode="MCP server exposing curated tools, resources and prompt templates; not a public end-user endpoint.",
        primary_consumers=("Copilot/Cursor/Claude internes", "agents Foundry", "équipe data/IT"),
        trigger="Un agent développeur ou un agent enterprise a besoin d’un contexte ou d’un outil Sofia.",
        sync_mode="agent_to_tool_protocol",
        data_direction="controlled_context_and_tool_calls",
        write_policy="read_only_by_default_tools_need_policy",
        human_gate="required_for_tools_with_external_side_effects",
        minimum_maturity=IntegrationMaturity.STAGING,
        risk=IntegrationRisk.MEDIUM,
        required_capabilities=("tool_schema", "resource_uris", "prompt_templates", "auth", "audit_log"),
        security_controls=("private network", "tool schema validation", "secret-free resources", "client allowlist"),
        failure_mode="return_structured_tool_error",
        first_milestone="Expose Sofia pattern catalog and read-only document QA prompt as MCP resources/prompts.",
        no_go_if=("MCP exposed publicly", "tools leak secrets", "no client identity"),
        connector_boundary=("Fabric", "Azure AI Search", "Context7 developer docs"),
        tags=("mcp", "context7", "developer_agent", "tools_resources_prompts"),
    ),
    IntegrationPattern(
        pattern_id="foundry_managed_agent",
        name="Sofia comme agent managé Azure AI Foundry",
        purpose="Bénéficier d’un hosting agent Microsoft-native: threads, outils, connaissances et connecteurs gouvernés.",
        embedding_mode="Foundry Agent Service as managed host; Sofia business core remains a callable policy layer or tool.",
        primary_consumers=("SI Microsoft", "équipes IA", "workflows Logic Apps/Power Platform"),
        trigger="Besoin d’industrialiser l’agent dans l’écosystème Microsoft avec outils et sources de connaissance managés.",
        sync_mode="managed_agent_threads_runs",
        data_direction="thread_messages_tools_and_knowledge_sources",
        write_policy="through_foundry_tool_connections_and_logic_apps_policy",
        human_gate="configured_per_tool_or_external_workflow",
        minimum_maturity=IntegrationMaturity.STAGING,
        risk=IntegrationRisk.MEDIUM,
        required_capabilities=("thread_retention_policy", "tool_connection_governance", "evaluation", "content_safety", "cost_monitoring"),
        security_controls=("managed identity", "connection scoping", "tenant isolation", "retention controls"),
        failure_mode="managed_run_error_plus_sofia_safe_handoff",
        first_milestone="Run Sofia policy core as an internal tool inside a Foundry agent, not as a replacement brain.",
        connector_boundary=("Azure AI Foundry", "Azure AI Search", "Microsoft Fabric", "Logic Apps"),
        tags=("foundry", "managed_agent", "microsoft_native", "threads"),
    ),
    IntegrationPattern(
        pattern_id="batch_backoffice_intelligence",
        name="Sofia comme moteur batch back-office",
        purpose="Classifier, résumer et préparer les demandes non temps réel: emails, tickets, documents, anomalies.",
        embedding_mode="Scheduled/queue worker that calls the Sofia business core and writes only draft outputs.",
        primary_consumers=("back-office", "superviseurs", "data quality"),
        trigger="Lot de tickets, mails, documents ou contrôles qualité.",
        sync_mode="batch_or_event_driven_async",
        data_direction="documents_or_cases_in_triage_out",
        write_policy="draft_labels_and_recommendations_only",
        human_gate="sample_review_and_high_risk_mandatory_review",
        minimum_maturity=IntegrationMaturity.STAGING,
        risk=IntegrationRisk.MEDIUM,
        required_capabilities=("queue", "idempotency", "deduplication", "retry_policy", "quality_sampling"),
        security_controls=("data minimization", "retention limits", "batch audit", "dead-letter queue"),
        failure_mode="dead_letter_plus_no_customer_visible_output",
        first_milestone="Classify 200 historical tickets offline and compare Sofia routing against human labels.",
        connector_boundary=("email", "ticketing", "SharePoint", "Fabric"),
        tags=("batch", "triage", "offline", "quality"),
    ),
    IntegrationPattern(
        pattern_id="analytics_evaluation_loop",
        name="Sofia comme boucle d’évaluation et amélioration continue",
        purpose="Mesurer qualité, groundedness, feedback, dérives et coûts avant d’élargir le périmètre.",
        embedding_mode="Telemetry and evaluation layer around every Sofia answer/run.",
        primary_consumers=("équipe IA", "DPO", "responsables métier", "SRE"),
        trigger="Chaque réponse, feedback utilisateur, audit qualité ou release candidate.",
        sync_mode="continuous_observability",
        data_direction="traces_feedback_metrics_to_dashboard",
        write_policy="metrics_only_no_business_write",
        human_gate="review_required_for_low_quality_or_sensitive_samples",
        minimum_maturity=IntegrationMaturity.DEMO,
        risk=IntegrationRisk.LOW,
        required_capabilities=("OpenTelemetry", "feedback_labels", "golden_dataset", "regression_tests", "cost_metrics"),
        security_controls=("no raw PII in traces", "role based dashboard", "data retention policy"),
        failure_mode="degrade_release_gate_not_customer_response",
        first_milestone="Create golden tests for Santé/Prévoyance/Retraite and block regressions in CI.",
        tags=("observability", "eval", "quality", "ci_cd"),
    ),
    IntegrationPattern(
        pattern_id="privacy_compliance_gateway",
        name="Sofia comme frontière conformité et confidentialité",
        purpose="Centraliser minimisation, anonymisation, export/suppression utilisateur et règles de conservation.",
        embedding_mode="Policy layer before storage, retrieval, logs and feedback.",
        primary_consumers=("DPO", "sécurité", "équipes produit"),
        trigger="Toute entrée contenant PII, demande DSAR, conservation, purge ou audit sécurité.",
        sync_mode="inline_policy_gate",
        data_direction="raw_input_to_minimized_state",
        write_policy="policy_decides_storage_scope",
        human_gate="DPO/admin for export/delete and sensitive exceptions",
        minimum_maturity=IntegrationMaturity.DEMO,
        risk=IntegrationRisk.LOW,
        required_capabilities=("PII scrubber", "hashed user ids", "export", "delete", "retention tags"),
        security_controls=("hash salt", "least privilege", "audit log", "role restricted endpoints"),
        failure_mode="refuse_storage_and_handoff",
        first_milestone="Make every new Sofia integration declare what data is stored, why, and for how long.",
        tags=("privacy", "gdpr", "compliance", "security"),
    ),
)


MATURITY_RANK = {
    IntegrationMaturity.DEMO: 0,
    IntegrationMaturity.STAGING: 1,
    IntegrationMaturity.PRODUCTION: 2,
}

RISK_PENALTY = {
    IntegrationRisk.LOW: 0.0,
    IntegrationRisk.MEDIUM: 0.06,
    IntegrationRisk.HIGH: 0.16,
    IntegrationRisk.CRITICAL: 0.3,
}


def list_integration_patterns() -> list[dict[str, Any]]:
    """Return the supported enterprise embedding patterns."""
    return [pattern.to_dict() for pattern in PATTERN_CATALOG]


def get_pattern(pattern_id: str) -> IntegrationPattern:
    for pattern in PATTERN_CATALOG:
        if pattern.pattern_id == pattern_id:
            return pattern
    raise KeyError(f"Unknown integration pattern: {pattern_id}")


def _as_tokens(values: Iterable[str] | None) -> set[str]:
    if not values:
        return set()
    tokens: set[str] = set()
    for value in values:
        normalized = normalise_text(value)
        tokens.add(normalized)
        tokens.update(part for part in normalized.replace("/", " ").replace("_", " ").split() if part)
    return tokens


def _safe_maturity(value: str | IntegrationMaturity | None) -> IntegrationMaturity:
    if isinstance(value, IntegrationMaturity):
        return value
    normalized = normalise_text(value or "staging")
    for maturity in IntegrationMaturity:
        if normalized == maturity.value:
            return maturity
    return IntegrationMaturity.STAGING


def _score_pattern(
    pattern: IntegrationPattern,
    *,
    classification: BusinessClassification,
    channels: set[str],
    systems: set[str],
    needs_realtime: bool,
    writes_allowed: bool,
    has_human_review: bool,
    maturity: IntegrationMaturity,
) -> tuple[float, list[str]]:
    score = 0.25
    reasons: list[str] = []
    tags = set(pattern.tags)
    consumers = _as_tokens(pattern.primary_consumers)
    boundaries = _as_tokens(pattern.connector_boundary)
    capabilities = _as_tokens(pattern.required_capabilities)

    route = classification.route.value
    intent = classification.intent
    escalation_required = classification.escalation.required

    if route in {"health", "retirement"}:
        if "rag" in tags or "human_in_loop" in tags or "api" in tags:
            score += 0.12
            reasons.append(f"fits_{route}_business_answering")
    if intent in {"document_search", "coverage_explanation"} and "rag" in tags:
        score += 0.25
        reasons.append("document_or_coverage_question_needs_rag")
    if intent in {"claim_status", "complaint", "human_handoff"} and "human_in_loop" in tags:
        score += 0.28
        reasons.append("case_or_complaint_needs_human_gate")
    if intent in {"retirement_projection", "arbitrage_simulation"} and pattern.pattern_id in {"human_review_queue", "api_gateway_chat", "rag_contract_qa_service"}:
        score += 0.18
        reasons.append("retirement_or_arbitrage_must_stay_advisory")
    if escalation_required and pattern.human_gate in {"mandatory", "advisor_must_accept_before_send_or_case_update", "required_when_sources_missing_or_low_groundedness"}:
        score += 0.3
        reasons.append("classification_requires_escalation")

    if channels & consumers:
        score += 0.16
        reasons.append("consumer_channel_match")
    if channels & tags:
        score += 0.12
        reasons.append("channel_tag_match")
    if systems & boundaries:
        score += 0.14
        reasons.append("target_system_boundary_match")
    if systems & tags:
        score += 0.12
        reasons.append("target_system_tag_match")

    if needs_realtime and pattern.sync_mode in {"streaming_or_near_realtime", "synchronous_request_response"}:
        score += 0.1
        reasons.append("realtime_or_sync_fit")
    if not needs_realtime and pattern.sync_mode in {"batch_or_event_driven_async", "continuous_observability", "asynchronous_case_review"}:
        score += 0.08
        reasons.append("async_fit")

    if writes_allowed:
        if "approval" in pattern.write_policy or "draft" in pattern.write_policy or "policy" in pattern.write_policy:
            score += 0.08
            reasons.append("write_policy_has_controls")
        if pattern.write_policy == "read_only":
            score -= 0.12
            reasons.append("read_only_pattern_cannot_execute_write")
    else:
        if pattern.write_policy in {"read_only", "draft_only", "read_only_until_connector_policy_exists"}:
            score += 0.12
            reasons.append("safe_for_read_only_phase")

    if has_human_review:
        if "human_in_loop" in tags or "approval" in pattern.human_gate or pattern.human_gate == "mandatory":
            score += 0.08
            reasons.append("review_workflow_available")
    elif pattern.risk in {IntegrationRisk.HIGH, IntegrationRisk.CRITICAL} or pattern.pattern_id == "workflow_orchestrator":
        score -= 0.24
        reasons.append("no_review_workflow_for_high_risk_pattern")

    if MATURITY_RANK[maturity] < MATURITY_RANK[pattern.minimum_maturity]:
        score -= 0.25
        reasons.append(f"requires_{pattern.minimum_maturity.value}_maturity")
    else:
        score += 0.04
        reasons.append("maturity_ok")

    if "hybrid_search" in capabilities and systems & {"azure ai search", "ai search", "search"}:
        score += 0.08
        reasons.append("azure_search_hybrid_ready")
    if pattern.pattern_id == "mcp_tool_resource_server" and systems & {"context7", "mcp", "copilot", "cursor"}:
        score += 0.22
        reasons.append("mcp_context7_developer_embedding")

    score -= RISK_PENALTY[pattern.risk]
    return max(0.0, min(1.0, score)), reasons


def recommend_integration_patterns(
    use_case: str,
    *,
    channels: Iterable[str] | None = None,
    systems: Iterable[str] | None = None,
    needs_realtime: bool = False,
    writes_allowed: bool = False,
    has_human_review: bool = True,
    maturity: str | IntegrationMaturity | None = "staging",
    top_k: int = 5,
) -> dict[str, Any]:
    """Rank integration patterns for a Sofia use case.

    The function is deterministic and safe to expose in API/MCP. It does not
    connect to external systems and therefore can be used early in architecture
    reviews before connector credentials exist.
    """
    selected_maturity = _safe_maturity(maturity)
    normalized_channels = _as_tokens(channels)
    normalized_systems = _as_tokens(systems)
    classification = classify_business_query(use_case)

    ranked: list[dict[str, Any]] = []
    for pattern in PATTERN_CATALOG:
        score, reasons = _score_pattern(
            pattern,
            classification=classification,
            channels=normalized_channels,
            systems=normalized_systems,
            needs_realtime=needs_realtime,
            writes_allowed=writes_allowed,
            has_human_review=has_human_review,
            maturity=selected_maturity,
        )
        ranked.append(pattern.to_dict(score=score, reasons=reasons))

    ranked.sort(key=lambda item: item["fit_score"], reverse=True)
    selected = ranked[: max(1, min(top_k, len(ranked)))]

    return {
        "use_case": use_case,
        "maturity": selected_maturity.value,
        "classification": classification.to_dict(),
        "recommended_patterns": selected,
        "architecture_guardrails": _architecture_guardrails(classification, writes_allowed, has_human_review),
    }


def _architecture_guardrails(classification: BusinessClassification, writes_allowed: bool, has_human_review: bool) -> list[str]:
    guardrails = [
        "Sofia must not become the system of record; business systems remain authoritative.",
        "All contractual answers need source citations or an explicit insufficiency warning.",
        "All integration writes must be idempotent, audited and role-scoped.",
    ]
    if classification.escalation.required:
        guardrails.append("This use case is classified as requiring human approval before final response or action.")
    if writes_allowed and not has_human_review:
        guardrails.append("No writes are acceptable without a human review or explicit tool policy gate.")
    if classification.route.value == "retirement":
        guardrails.append("Retirement/providence outputs must be advisory/indicative unless validated by an authorized expert.")
    return guardrails
