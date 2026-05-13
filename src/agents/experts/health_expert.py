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


class ClaimStatusInput(BaseModel):
    claim_id: str = Field(description="L'identifiant du remboursement")


class PartnerOpticianInput(BaseModel):
    postal_code: str = Field(description="Le code postal de la recherche")


@tool
async def check_claim_status(claim_id: str) -> str:
    """Vérifie l'état d'un remboursement santé via l'ID de demande."""
    await asyncio.sleep(0.05)
    return f"Le remboursement pour la demande {claim_id} doit être vérifié dans le système métier avant confirmation au client."


@tool
async def find_partner_optician(postal_code: str) -> str:
    """Trouve un opticien partenaire du réseau applicable le plus proche."""
    await asyncio.sleep(0.05)
    return f"Un conseiller doit confirmer le réseau partenaire applicable au contrat près du {postal_code}."


class HealthExpert:
    """Health domain expert for GEREP queries."""

    def __init__(self):
        self.settings = get_settings()
        self.tools = [check_claim_status, find_partner_optician]
        self._model: AzureChatOpenAI | None = None
        self._model_with_tools = None

    @property
    def model(self) -> AzureChatOpenAI:
        if self._model is None:
            self._model = create_chat_model(
                deployment=os.getenv("AZURE_OPENAI_HEALTH_DEPLOYMENT", self.settings.azure_openai_premium_deployment),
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
                "Tu es le spécialiste Santé de GEREP. Aide l'assuré pour remboursements, garanties, optique, dentaire, "
                "hospitalisation et orientation réseau. Tu ne promets jamais une prise en charge non vérifiée."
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
                "Tu es l'expert Santé de GEREP. Réponds en français, avec prudence métier. "
                "Ne donne jamais de garantie définitive sans source contractuelle. "
                "Pour un montant, un remboursement, un devis, une réclamation ou un dossier individuel, prépare la réponse mais demande validation conseiller. "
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
