"""Sofia Cognitive Hub - production-hardened LangGraph orchestrator."""
from __future__ import annotations

import hashlib
import logging
import time
import uuid
from typing import Annotated, Any, AsyncGenerator, Literal, Optional, TypedDict

from src.utils.langchain_compat import (
    END,
    AIMessage,
    AzureChatOpenAI,
    BaseMessage,
    HumanMessage,
    LANGGRAPH_AVAILABLE,
    MemorySaver,
    StateGraph,
    SystemMessage,
    add_messages,
)

from src.domain import (
    BusinessRoute,
    build_safe_business_answer,
    classify_business_query,
    evaluate_groundedness,
    get_local_knowledge_base,
)
from src.domain.response_builder import enforce_grounding
from src.utils.config import get_settings
from src.infrastructure.azure_openai_factory import create_chat_model, azure_openai_auth_plan
from src.utils.guardrails import SofiaGuardrail
from src.utils.metrics import get_metrics_tracker
from src.utils.pii_scrubber import SofiaPiiScrubber
from src.utils.reranker import get_reranker
from src.utils.safety_auditor import SofiaSafetyAuditor
from src.utils.semantic_cache import get_semantic_cache
from src.utils.vector_store import get_memory

logger = logging.getLogger(__name__)

ExpertRoute = Literal["health", "retirement", "general", "blocked", "degrade"]


class EliteAgentState(TypedDict, total=False):
    """LangGraph state. Keep it dict-like; do not use Pydantic here."""

    input: str
    messages: Annotated[list[BaseMessage], add_messages]
    context: str
    next_step: ExpertRoute
    errors: list[str]
    retry_count: int
    sentiment_score: float
    model_tier: str
    session_config: dict[str, Any]
    groundedness_score: float
    cached_response: Optional[str]
    akio_metadata: dict[str, Any]
    last_error: Optional[str]
    user_id_hash: str
    security_reason: Optional[str]
    classification: dict[str, Any]
    retrieval_diagnostics: dict[str, Any]
    groundedness: dict[str, Any]


EXPERT_ROUTES: dict[str, str] = {
    "HEALTH": "health",
    "SANTE": "health",
    "SANTÉ": "health",
    "OPTIC": "health",
    "DENTA": "health",
    "HOSP": "health",
    "1": "health",
    "RETIRE": "retirement",
    "RETRAITE": "retirement",
    "PREVOYANCE": "retirement",
    "PRÉVOYANCE": "retirement",
    "PENSION": "retirement",
    "2": "retirement",
}


HEALTH_KEYWORDS = ("santé", "sante", "remboursement", "optique", "opticien", "dentaire", "hospitalisation", "garantie santé")
RETIREMENT_KEYWORDS = ("retraite", "prévoyance", "prevoyance", "pension", "per", "épargne", "epargne", "arbitrage")


def route_expert(dnis: str = "", ivr: str = "", query: str = "") -> ExpertRoute:
    """Deterministic routing from metadata and query content.

    The old implementation was a brittle keyword switch. Keep the public helper
    for backward compatibility, but delegate the real decision to the business
    classifier so tests, API and orchestration use exactly the same rules.
    """
    classification = classify_business_query(query, {"dnis": dnis, "ivr": ivr})
    return classification.route.value  # type: ignore[return-value]


def hash_user_id(user_id: str) -> str:
    salt = get_settings().user_hash_salt
    return hashlib.sha256(f"{salt}:{user_id}".encode("utf-8")).hexdigest()




class _FallbackSofiaGraph:
    """Deterministic mini-runner used only when LangGraph is absent.

    It mirrors the production graph enough for local audits and unit tests. The
    production image still uses LangGraph checkpointing when the dependency is
    installed.
    """

    def __init__(self, supervisor: "ZenithSupervisor") -> None:
        self.supervisor = supervisor

    @staticmethod
    def _merge(state: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
        for key, value in (update or {}).items():
            if key == "messages" and value:
                state[key] = list(state.get(key) or []) + list(value)
            else:
                state[key] = value
        return state

    async def ainvoke(self, state: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
        s = dict(state)
        self._merge(s, await self.supervisor.ingestion_node(s))
        self._merge(s, await self.supervisor.safety_gate_node(s))
        if s.get("next_step") == "blocked":
            self._merge(s, await self.supervisor.reflection_node(s))
            return s
        self._merge(s, await self.supervisor.token_guard_node(s))
        self._merge(s, await self.supervisor.semantic_cache_node(s))
        if s.get("cached_response"):
            self._merge(s, await self.supervisor.reflection_node(s))
            return s
        self._merge(s, await self.supervisor.rag_retrieval_node(s))
        self._merge(s, await self.supervisor.config_orchestrator(s))
        if s.get("next_step") == "health":
            self._merge(s, await self.supervisor.health_expert.call_expert(s))
        elif s.get("next_step") == "retirement":
            self._merge(s, await self.supervisor.retirement_expert.call_expert(s))
        else:
            self._merge(s, await self.supervisor.general_generation_node(s))
        self._merge(s, await self.supervisor.reflection_node(s))
        return s


class ZenithSupervisor:
    """Main controller for Sofia's deterministic orchestration."""

    def __init__(self):
        self.settings = get_settings()
        self.guardrail = SofiaGuardrail()
        self.safety_auditor = SofiaSafetyAuditor()
        self.pii_scrubber = SofiaPiiScrubber()
        self.semantic_cache = get_semantic_cache()
        self.metrics = get_metrics_tracker()
        self._health_expert = None
        self._retirement_expert = None
        self._general_model: AzureChatOpenAI | None = None
        self.setup_graph()

    @property
    def health_expert(self):
        if self._health_expert is None:
            from src.agents.experts.health_expert import HealthExpert

            self._health_expert = HealthExpert()
        return self._health_expert

    @property
    def retirement_expert(self):
        if self._retirement_expert is None:
            from src.agents.experts.retirement_expert import RetirementExpert

            self._retirement_expert = RetirementExpert()
        return self._retirement_expert

    @property
    def general_model(self) -> AzureChatOpenAI:
        if self._general_model is None:
            self._general_model = create_chat_model(temperature=0)
        return self._general_model

    def _latency(self, node: str, started_at: float) -> None:
        try:
            self.metrics.record_latency(node, (time.perf_counter() - started_at) * 1000)
        except Exception:
            logger.debug("Metrics tracker unavailable for node=%s", node, exc_info=True)

    async def ingestion_node(self, state: EliteAgentState) -> dict[str, Any]:
        started_at = time.perf_counter()
        try:
            metadata = state.get("akio_metadata") or {}
            classification = classify_business_query(state.get("input", ""), metadata)
            target = classification.route.value
            messages = list(state.get("messages") or [])
            if state.get("input") and not messages:
                messages.append(HumanMessage(content=state["input"]))
            return {
                "next_step": target,
                "messages": messages,
                "classification": classification.to_dict(),
            }
        finally:
            self._latency("ingestion", started_at)

    async def safety_gate_node(self, state: EliteAgentState) -> dict[str, Any]:
        """Fail-closed layered safety gate."""
        started_at = time.perf_counter()
        user_input = state.get("input", "")
        try:
            guardrail_ok, reason = await self.guardrail.check_input(user_input)
            if not guardrail_ok:
                self.metrics.record_error("security_violation")
                return {
                    "next_step": "blocked",
                    "errors": ["security_violation"],
                    "security_reason": reason or "guardrail_block",
                    "messages": [AIMessage(content="Je ne peux pas traiter cette demande car elle a été bloquée par les contrôles de sécurité.")],
                }

            jailbreak_ok = await self.safety_auditor.check_jailbreak(user_input)
            if not jailbreak_ok:
                self.metrics.record_error("jailbreak_violation")
                return {
                    "next_step": "blocked",
                    "errors": ["jailbreak_violation"],
                    "security_reason": "content_safety_jailbreak",
                    "messages": [AIMessage(content="Je ne peux pas traiter cette demande car elle ressemble à une tentative de contournement des règles de sécurité.")],
                }
            return {}
        except Exception as exc:
            logger.exception("Safety gate failed; failing closed")
            self.metrics.record_error("safety_gate_unavailable")
            return {
                "next_step": "blocked",
                "errors": ["safety_system_unavailable"],
                "security_reason": "safety_gate_exception",
                "messages": [AIMessage(content="Le contrôle de sécurité est momentanément indisponible. Par précaution, je transfère la demande à un conseiller.")],
            }
        finally:
            self._latency("safety_gate", started_at)

    async def token_guard_node(self, state: EliteAgentState) -> dict[str, Any]:
        route = state.get("next_step", "general")
        return {"model_tier": self.settings.azure_openai_deployment if route == "general" else self.settings.azure_openai_premium_deployment}

    async def semantic_cache_node(self, state: EliteAgentState) -> dict[str, Any]:
        started_at = time.perf_counter()
        query = state.get("input", "")
        try:
            cached = await self.semantic_cache.get(query)
            if cached:
                return {"cached_response": cached, "messages": [AIMessage(content=cached)]}
        except Exception as exc:
            logger.warning("Semantic cache unavailable: %s", exc)
            self.metrics.record_error("cache_failure")
        finally:
            self._latency("semantic_cache", started_at)
        return {}

    async def rag_retrieval_node(self, state: EliteAgentState) -> dict[str, Any]:
        started_at = time.perf_counter()
        query = state.get("input", "")
        classification_payload = state.get("classification") or {}
        route = classification_payload.get("route", state.get("next_step", "general"))
        diagnostics: dict[str, Any] = {"backend": "none", "source_count": 0, "confidence": 0.0}
        try:
            try:
                vector_store = get_memory()
                search_results = await vector_store.search(query, k=10)
                diagnostics["backend"] = "vector_store"
            except Exception as exc:
                logger.warning("Primary RAG retrieval failed; using local knowledge fallback error=%s", exc.__class__.__name__)
                self.metrics.record_error("rag_failure")
                search_results = []

            if not search_results:
                search_results = get_local_knowledge_base().search(query, route=route, top_k=5)
                diagnostics["backend"] = "local_lexical_knowledge" if search_results else "none"

            if not search_results:
                return {"context": "", "retrieval_diagnostics": diagnostics}

            try:
                reranked = await get_reranker().rerank(query, search_results, top_n=5)
            except Exception:
                logger.debug("Reranker unavailable; keeping retrieval order", exc_info=True)
                reranked = search_results[:5]

            context_parts: list[str] = []
            scores: list[float] = []
            for doc in reranked:
                source = doc.get("source") or doc.get("metadata", {}).get("source", "unknown")
                content = doc.get("content") or doc.get("page_content") or ""
                score = float(doc.get("rerank_score", doc.get("score", 0.0)) or 0.0)
                scores.append(score)
                context_parts.append(f"[Source: {source}]\n{content[:1200]}")
            context = "\n\n".join(context_parts)[: self.settings.max_context_chars]
            diagnostics.update({
                "source_count": len(reranked),
                "confidence": round(max(scores) if scores else 0.0, 3),
                "sources": [doc.get("source") or doc.get("metadata", {}).get("source", "unknown") for doc in reranked],
            })
            return {"context": context, "retrieval_diagnostics": diagnostics}
        finally:
            self._latency("rag_retrieval", started_at)

    async def config_orchestrator(self, state: EliteAgentState) -> dict[str, Any]:
        started_at = time.perf_counter()
        try:
            route = state.get("next_step", "general")
            config = {"instructions": "Sofia, assistante Gerep générale.", "tools": []}
            if route == "health":
                config = self.health_expert.get_session_config()
            elif route == "retirement":
                config = self.retirement_expert.get_session_config()
            if state.get("sentiment_score", 0.0) < -0.5:
                config["instructions"] = "[EMPATHY MODE] Répondre avec calme et pédagogie.\n" + config["instructions"]
            return {"session_config": config}
        finally:
            self._latency("config_orchestrator", started_at)

    async def general_generation_node(self, state: EliteAgentState) -> dict[str, Any]:
        started_at = time.perf_counter()
        query = state.get("input", "")
        context = state.get("context", "")
        classification = classify_business_query(query, state.get("akio_metadata") or {})
        try:
            if not azure_openai_auth_plan().ready:
                if self.settings.allow_dev_fallbacks:
                    answer = build_safe_business_answer(query, classification, context)
                    groundedness = evaluate_groundedness(answer, context).to_dict()
                    return {"messages": [AIMessage(content=answer)], "groundedness": groundedness}
                raise RuntimeError("Azure OpenAI is not configured")

            messages = [
                SystemMessage(
                    content=(
                        "Tu es Sofia, assistante GEREP. Réponds en français, de manière utile, prudente et concise. "
                        "Tu n'es pas le système de gestion: ne confirme jamais un montant, un droit ou un statut individuel sans source. "
                        "Structure la réponse: réponse courte, éléments à vérifier, prochaine action. "
                        "Escalade vers un conseiller si le cas est individuel, sensible, litigieux ou financier. "
                        "Quand tu utilises le contexte, cite les sources sous la forme [Source: nom].\n\n"
                        f"Classification métier: {classification.to_dict()}\n\n"
                        f"Contexte disponible:\n{context}"
                    )
                ),
                HumanMessage(content=query),
            ]
            response = await self.general_model.ainvoke(messages)
            content = enforce_grounding(getattr(response, "content", "") or "", context, classification)
            groundedness = evaluate_groundedness(content, context).to_dict()
            return {"messages": [AIMessage(content=content)], "groundedness": groundedness}
        except Exception:
            logger.exception("General generation failed")
            self.metrics.record_error("generation_failure")
            fallback = build_safe_business_answer(query, classification, context)
            return {
                "messages": [AIMessage(content=fallback)],
                "last_error": "generation_fallback_used",
                "retry_count": state.get("retry_count", 0) + 1,
                "groundedness": evaluate_groundedness(fallback, context).to_dict(),
            }
        finally:
            self._latency("general_generation", started_at)

    async def reflection_node(self, state: EliteAgentState) -> dict[str, Any]:
        if state.get("last_error"):
            safe_error = await self.pii_scrubber.scrub_text(state.get("last_error", ""))
            logger.warning("Agent failed safely: %s", safe_error)
            return {
                "messages": [
                    AIMessage(
                        content="Je suis désolée, je n'ai pas pu traiter la demande correctement. Un conseiller GEREP doit reprendre ce cas."
                    )
                ]
            }
        messages = state.get("messages") or []
        if not messages:
            return {"messages": [AIMessage(content="Je n'ai pas pu générer de réponse exploitable.")]}
        return {}

    async def feedback_collection_node(self, state: EliteAgentState) -> dict[str, Any]:
        """No-op by design: feedback is submitted explicitly through the API."""
        return {}

    async def graceful_degradation_node(self, state: EliteAgentState) -> dict[str, Any]:
        return {
            "messages": [
                AIMessage(
                    content="Je suis désolée, mes systèmes d'information sont momentanément indisponibles. Un conseiller GEREP doit reprendre la demande."
                )
            ]
        }

    def setup_graph(self) -> None:
        if not LANGGRAPH_AVAILABLE:
            self.graph = _FallbackSofiaGraph(self)
            return
        from src.agents.subgraphs.action_hub import tool_node

        workflow = StateGraph(EliteAgentState)
        workflow.add_node("ingestion", self.ingestion_node)
        workflow.add_node("safety_gate", self.safety_gate_node)
        workflow.add_node("token_guard", self.token_guard_node)
        workflow.add_node("semantic_cache", self.semantic_cache_node)
        workflow.add_node("rag_retrieval", self.rag_retrieval_node)
        workflow.add_node("config_gen", self.config_orchestrator)
        workflow.add_node("expert_health", self.health_expert.call_expert)
        workflow.add_node("expert_retirement", self.retirement_expert.call_expert)
        workflow.add_node("general_generation", self.general_generation_node)
        workflow.add_node("tools", tool_node)
        workflow.add_node("reflection", self.reflection_node)
        workflow.add_node("feedback_collection", self.feedback_collection_node)
        workflow.add_node("graceful_degradation", self.graceful_degradation_node)

        workflow.set_entry_point("ingestion")
        workflow.add_edge("ingestion", "safety_gate")

        def after_safety(state: EliteAgentState) -> str:
            return "reflection" if state.get("next_step") == "blocked" else "token_guard"

        workflow.add_conditional_edges("safety_gate", after_safety, {"reflection": "reflection", "token_guard": "token_guard"})
        workflow.add_edge("token_guard", "semantic_cache")

        workflow.add_conditional_edges(
            "semantic_cache",
            lambda state: "reflection" if state.get("cached_response") else "rag_retrieval",
            {"reflection": "reflection", "rag_retrieval": "rag_retrieval"},
        )
        workflow.add_edge("rag_retrieval", "config_gen")

        def after_config(state: EliteAgentState) -> str:
            route = state.get("next_step", "general")
            if route == "health":
                return "expert_health"
            if route == "retirement":
                return "expert_retirement"
            return "general_generation"

        workflow.add_conditional_edges(
            "config_gen",
            after_config,
            {
                "expert_health": "expert_health",
                "expert_retirement": "expert_retirement",
                "general_generation": "general_generation",
            },
        )

        def should_continue(state: EliteAgentState) -> str:
            messages = state.get("messages") or []
            last_message = messages[-1] if messages else None
            if getattr(last_message, "tool_calls", None):
                return "tools"
            return "reflection"

        workflow.add_conditional_edges("expert_health", should_continue, {"tools": "tools", "reflection": "reflection"})
        workflow.add_conditional_edges("expert_retirement", should_continue, {"tools": "tools", "reflection": "reflection"})
        workflow.add_edge("general_generation", "reflection")

        def route_from_tools(state: EliteAgentState) -> str:
            return "expert_health" if state.get("next_step") == "health" else "expert_retirement"

        workflow.add_conditional_edges("tools", route_from_tools, {"expert_health": "expert_health", "expert_retirement": "expert_retirement"})
        workflow.add_edge("reflection", "feedback_collection")
        workflow.add_edge("feedback_collection", END)
        workflow.add_edge("graceful_degradation", END)

        self.graph = workflow.compile(checkpointer=MemorySaver())

    async def run(self, query: str, config: dict | None = None, *, user_id_hash: str | None = None, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        if config is None:
            config = {"configurable": {"thread_id": str(uuid.uuid4())}}
        initial_state: EliteAgentState = {
            "input": query,
            "messages": [],
            "context": "",
            "next_step": "general",
            "errors": [],
            "retry_count": 0,
            "akio_metadata": metadata or {},
            "user_id_hash": user_id_hash or "anonymous",
            "classification": {},
            "retrieval_diagnostics": {},
            "groundedness": {},
        }
        try:
            result = await self.graph.ainvoke(initial_state, config=config)
            messages = result.get("messages", [])
            final_message = messages[-1] if messages else None
            content = getattr(final_message, "content", None) or result.get("cached_response") or "No response generated."
            # Store successful generated answers in semantic cache only when not already cached.
            if query and content and not result.get("cached_response") and not result.get("errors"):
                try:
                    await self.semantic_cache.set(query, content)
                except Exception:
                    logger.debug("Semantic cache set skipped", exc_info=True)
            return {
                "analysis": content,
                "thread_id": config.get("configurable", {}).get("thread_id", ""),
                "cached_response": result.get("cached_response"),
                "waiting_for_approval": result.get("next_step") == "blocked" or bool((result.get("classification") or {}).get("escalation", {}).get("required")),
                "classification": result.get("classification", {}),
                "retrieval_diagnostics": result.get("retrieval_diagnostics", {}),
                "groundedness": result.get("groundedness", {}),
                "errors": result.get("errors", []),
            }
        except Exception:
            logger.exception("Error in Sofia run")
            return {
                "analysis": "Je suis désolée, un incident technique empêche le traitement de la demande. Un conseiller doit reprendre ce cas.",
                "thread_id": config.get("configurable", {}).get("thread_id", ""),
                "last_error": "orchestration_error",
                "errors": ["orchestration_error"],
            }

    async def stream_run(self, query: str, config: dict | None = None) -> AsyncGenerator[str, None]:
        result = await self.run(query, config=config)
        content = result.get("analysis", "")
        for index in range(0, len(content), 120):
            yield content[index : index + 120]
