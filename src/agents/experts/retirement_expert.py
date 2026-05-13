from __future__ import annotations

import asyncio
import os
from typing import Any

from src.utils.langchain_compat import AIMessage, AzureChatOpenAI, HumanMessage, SystemMessage, tool
from pydantic import BaseModel, Field

from src.domain import build_safe_business_answer, classify_business_query, evaluate_groundedness
from src.domain.response_builder import enforce_grounding
from src.utils.config import get_settings
from src.infrastructure.azure_openai_factory import create_chat_model, azure_openai_auth_plan


class RetirementProjectionInput(BaseModel):
    current_age: int = Field(description="L'âge actuel de l'assuré")
    saving_rate: float = Field(description="Le taux d'épargne mensuel espéré en pourcentage")


class ArbitrageSimulationInput(BaseModel):
    fund_id: str = Field(description="Identifiant du fonds de placement")
    risk_level: str = Field(description="Niveau de risque cible: prudent, equilibre, dynamique")


@tool
async def calculate_retirement_projection(current_age: int, saving_rate: float) -> str:
    """Calcule une estimation simplifiée de la retraite future d'un assuré."""
    await asyncio.sleep(0.05)
    return (
        f"Projection indicative pour un âge actuel de {current_age} ans avec un taux {saving_rate}% : "
        "une simulation officielle doit être confirmée avec les données contractuelles."
    )


@tool
async def simulate_arbitrage(fund_id: str, risk_level: str) -> str:
    """Simule un changement d'allocation d'actifs pour le plan épargne retraite."""
    await asyncio.sleep(0.05)
    return (
        f"Simulation indicative pour le fonds {fund_id} avec profil {risk_level}. "
        "La performance passée ou projetée ne garantit pas la performance future et ne vaut pas conseil financier personnalisé."
    )


class RetirementExpert:
    """Retirement and providence domain expert for GEREP queries."""

    def __init__(self):
        self.settings = get_settings()
        self.tools = [calculate_retirement_projection, simulate_arbitrage]
        self._model: AzureChatOpenAI | None = None
        self._model_with_tools = None

    @property
    def model(self) -> AzureChatOpenAI:
        if self._model is None:
            self._model = create_chat_model(
                deployment=os.getenv("AZURE_OPENAI_RETIREMENT_DEPLOYMENT", self.settings.azure_openai_premium_deployment),
                temperature=0,
            )
        return self._model

    @property
    def model_with_tools(self):
        if self._model_with_tools is None:
            self._model_with_tools = self.model.bind_tools(self.tools)
        return self._model_with_tools

    def get_session_config(self) -> dict[str, Any]:
        from src.utils.langchain_compat import convert_to_openai_tool

        return {
            "instructions": (
                "Tu es l'expert Retraite/Prévoyance de GEREP. Tu expliques, tu cadres les risques, "
                "mais tu ne fournis pas de conseil financier personnalisé ni de décision contractuelle sans source."
            ),
            "tools": [convert_to_openai_tool(t) for t in self.tools],
        }

    async def call_expert(self, state: dict[str, Any]) -> dict[str, Any]:
        messages = list(state.get("messages") or [])
        query = state.get("input", "")
        context = state.get("context") or ""
        classification = classify_business_query(query, state.get("akio_metadata") or {})

        if not azure_openai_auth_plan().ready:
            answer = build_safe_business_answer(query, classification, context)
            return {"messages": [AIMessage(content=answer)], "groundedness": evaluate_groundedness(answer, context).to_dict()}

        system_prompt = SystemMessage(
            content=(
                "Tu es l'expert Retraite et Prévoyance de GEREP. Réponds en français. "
                "Distingue clairement les informations contractuelles, les simulations indicatives et les actions nécessitant un conseiller. "
                "Escalade systématiquement tout arbitrage engageant, litige, décès, invalidité, incapacité ou décision financière. "
                "Utilise le contexte RAG ci-dessous s'il existe et cite les sources sous la forme [Source: ...].\n\n"
                f"Classification métier: {classification.to_dict()}\n\n"
                f"Contexte:\n{context}"
            )
        )
        if not messages and query:
            messages.append(HumanMessage(content=query))
        response = await self.model_with_tools.ainvoke([system_prompt] + messages)
        content = enforce_grounding(getattr(response, "content", "") or "", context, classification)
        return {"messages": [AIMessage(content=content)], "groundedness": evaluate_groundedness(content, context).to_dict()}
