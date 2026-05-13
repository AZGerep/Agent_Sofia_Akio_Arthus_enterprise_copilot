"""Local lexical knowledge base for offline/staging Sofia behavior.

This is not a replacement for Azure AI Search. It is a deterministic safety net
for demos, unit tests and degraded mode. It gives the agent a minimum business
knowledge base instead of returning a useless "model not configured" message.
"""
from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from src.domain.business import BusinessRoute, normalise_text, tokenise

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class KnowledgeDocument:
    source: str
    title: str
    route: BusinessRoute
    content: str
    tags: tuple[str, ...] = ()

    def to_result(self, score: float) -> dict[str, object]:
        return {
            "content": self.content,
            "source": self.source,
            "metadata": {"title": self.title, "route": self.route.value, "tags": list(self.tags), "local": True},
            "score": round(score, 4),
        }


BUILTIN_DOCUMENTS: tuple[KnowledgeDocument, ...] = (
    KnowledgeDocument(
        source="builtin-sante-remboursement.md",
        title="Remboursement santé - principes de réponse",
        route=BusinessRoute.HEALTH,
        tags=("sante", "remboursement", "garantie"),
        content=(
            "Pour une question de remboursement santé, Sofia doit distinguer le principe général et le cas individuel. "
            "Elle peut expliquer qu'un remboursement dépend du contrat, de la base de remboursement, du niveau de garantie, "
            "de l'éventuelle prise en charge par la Sécurité sociale et des justificatifs transmis. Elle ne doit pas promettre "
            "un montant exact sans tableau de garanties ou vérification dans le système de gestion. Pour un dossier précis, elle "
            "oriente vers un conseiller ou demande les éléments nécessaires sans exposer de données personnelles."
        ),
    ),
    KnowledgeDocument(
        source="builtin-sante-optique-dentaire.md",
        title="Optique / dentaire / hospitalisation",
        route=BusinessRoute.HEALTH,
        tags=("optique", "dentaire", "hospitalisation"),
        content=(
            "Pour l'optique, le dentaire et l'hospitalisation, Sofia peut expliquer les notions de forfait, plafond, période de "
            "renouvellement, réseau partenaire, prise en charge préalable et reste à charge. Les réponses doivent inviter à consulter "
            "la notice ou le tableau de garanties pour le contrat exact. Les réseaux partenaires et devis doivent être vérifiés avant "
            "toute confirmation opérationnelle."
        ),
    ),
    KnowledgeDocument(
        source="builtin-prevoyance.md",
        title="Prévoyance collective - prudence métier",
        route=BusinessRoute.RETIREMENT,
        tags=("prevoyance", "incapacite", "invalidite", "deces"),
        content=(
            "La prévoyance collective couvre généralement des situations comme l'arrêt de travail, l'incapacité, l'invalidité ou le décès, "
            "selon le contrat souscrit. Sofia doit rester prudente, rappeler que les conditions d'ouverture des droits, franchises, délais, "
            "plafonds et justificatifs varient par contrat, et escalader les situations sensibles ou litigieuses vers un expert back-office."
        ),
    ),
    KnowledgeDocument(
        source="builtin-retraite-simulation.md",
        title="Retraite collective - simulation indicative",
        route=BusinessRoute.RETIREMENT,
        tags=("retraite", "simulation", "arbitrage", "epargne"),
        content=(
            "Les projections retraite, arbitrages et choix de supports doivent être présentés comme indicatifs. Sofia ne doit pas produire "
            "de conseil financier personnalisé, ni garantir une performance. Elle peut expliquer les concepts, préparer les éléments à vérifier "
            "et recommander une validation conseiller pour toute décision engageante."
        ),
    ),
    KnowledgeDocument(
        source="builtin-handoff.md",
        title="Escalade humaine et transparence",
        route=BusinessRoute.GENERAL,
        tags=("escalade", "conseiller", "securite"),
        content=(
            "Sofia doit transférer ou recommander une revue humaine lorsque la demande contient un cas individuel, une réclamation, une donnée "
            "personnelle sensible, une situation médicale sensible, une décision financière engageante ou une information contractuelle absente "
            "des sources disponibles. La réponse doit être utile mais honnête sur ses limites."
        ),
    ),
)


def _stable_source_for(path: Path) -> str:
    return f"local-{hashlib.sha256(str(path).encode()).hexdigest()[:10]}-{path.name}"


class LocalKnowledgeBase:
    """Small BM25-like lexical store with source-aware outputs."""

    def __init__(self, documents: Iterable[KnowledgeDocument] | None = None, knowledge_dir: str | None = None) -> None:
        self.documents = list(documents or BUILTIN_DOCUMENTS)
        self.knowledge_dir = Path(knowledge_dir or os.getenv("SOFIA_KNOWLEDGE_DIR", "knowledge_base"))
        self._loaded_external = False

    def _load_external_once(self) -> None:
        if self._loaded_external:
            return
        self._loaded_external = True
        if not self.knowledge_dir.exists():
            return
        for path in sorted(self.knowledge_dir.glob("*.md")):
            try:
                content = path.read_text(encoding="utf-8").strip()
            except OSError:
                logger.warning("Unable to read local knowledge file name=%s", path.name)
                continue
            if not content:
                continue
            route = BusinessRoute.GENERAL
            normalized = normalise_text(content + " " + path.name)
            if any(term in normalized for term in ("sante", "remboursement", "optique", "dentaire")):
                route = BusinessRoute.HEALTH
            elif any(term in normalized for term in ("retraite", "prevoyance", "arbitrage", "invalidite")):
                route = BusinessRoute.RETIREMENT
            self.documents.append(
                KnowledgeDocument(
                    source=_stable_source_for(path),
                    title=path.stem.replace("_", " ").title(),
                    route=route,
                    content=content,
                    tags=("local_file",),
                )
            )

    def search(self, query: str, route: BusinessRoute | str | None = None, top_k: int = 5) -> list[dict[str, object]]:
        self._load_external_once()
        query_tokens = tokenise(query)
        if not query_tokens:
            return []
        selected_route = BusinessRoute(route) if route and not isinstance(route, BusinessRoute) else route
        scored: list[tuple[float, KnowledgeDocument]] = []
        for doc in self.documents:
            if selected_route and doc.route not in {selected_route, BusinessRoute.GENERAL}:
                continue
            doc_tokens = tokenise(" ".join((doc.title, doc.content, " ".join(doc.tags))))
            overlap = query_tokens & doc_tokens
            if not overlap:
                continue
            route_boost = 0.25 if selected_route and doc.route == selected_route else 0.0
            general_boost = 0.08 if doc.route == BusinessRoute.GENERAL else 0.0
            score = (len(overlap) / max(len(query_tokens), 1)) + route_boost + general_boost
            scored.append((min(1.0, score), doc))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [doc.to_result(score) for score, doc in scored[:top_k]]


def get_local_knowledge_base() -> LocalKnowledgeBase:
    if not hasattr(get_local_knowledge_base, "_instance"):
        get_local_knowledge_base._instance = LocalKnowledgeBase()
    return get_local_knowledge_base._instance
