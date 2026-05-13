# Agent Sofia — GEREP Cognitive Hub

Sofia est un agent IA métier pour GEREP, orienté **Santé / Prévoyance / Retraite collective**.

Son objectif n'est pas de “faire parler un LLM”. Son objectif est de servir de **hub cognitif omnicanal** : comprendre une demande client/conseiller, router vers le bon expert métier, récupérer du contexte documentaire, répondre avec prudence et déclencher une revue humaine quand le risque métier l'exige.

## Capacités cœur métier

- Classification déterministe : Santé, Retraite/Prévoyance, Général.
- Intentions détectées : remboursement, garantie, réseau optique/dentaire, recherche documentaire, simulation retraite, arbitrage, bénéficiaire, réclamation, handoff humain.
- Extraction d'entités : numéros de dossier, codes postaux, montants, pourcentages.
- Détection de risques : cas individuel, donnée personnelle, litige, situation sensible, conseil financier, demande de montant exact.
- Escalade humaine : back-office, expert prévoyance, conseiller retraite, réclamations, front-office.
- RAG source-aware : vector store primaire + fallback local lexical pour dev/staging/degraded mode.
- Réponses métier sûres : pas de promesse contractuelle sans source, citations `[Source: ...]`, score de groundedness.
- API `/chat` enrichie : réponse, citations, classification, diagnostics de retrieval, groundedness, status.

## Stack prévue

- API : FastAPI
- Orchestration : LangGraph quand disponible, fallback déterministe local pour tests/audit
- IA : Azure OpenAI
- RAG production : Azure AI Search
- Secrets : Azure Key Vault
- Observabilité : OpenTelemetry / Azure Monitor / Prometheus
- Connecteurs cibles : Akio, Arthus/Oracle, Microsoft Fabric

## Développement local

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
```

Le cœur métier est testable même dans un environnement allégé sans LangChain/LangGraph installés, grâce à `src/utils/langchain_compat.py`.

## Exemple de réponse `/chat`

`/chat` retourne maintenant :

```json
{
  "thread_id": "...",
  "reply": "...",
  "citations": ["builtin-sante-remboursement.md"],
  "status": "pending_approval",
  "classification": {
    "route": "health",
    "intent": "coverage_explanation",
    "risk_flags": ["exact_benefit_requested"],
    "escalation": {"required": true, "queue": "backoffice"}
  },
  "retrieval_diagnostics": {
    "backend": "local_lexical_knowledge",
    "source_count": 3,
    "confidence": 0.32
  },
  "groundedness": {
    "score": 0.95,
    "missing_citations": false
  },
  "errors": []
}
```

## Production stance

Le cœur métier est maintenant exploitable pour staging/démo sérieuse. Le projet reste **NO-GO full production** tant que les vrais connecteurs Akio, Arthus, Fabric, Azure AI Search et Key Vault n'ont pas été intégrés et validés en E2E.

Voir `docs/SOFIA_FUNCTIONAL_UPGRADE_REPORT.md` pour le détail des changements.


## Sofia Voice Assist / Call Center Copilot

Sofia peut maintenant être utilisée comme copilote téléphonique temps réel. Le module ne dépend pas encore d'un connecteur téléphonie : il consomme des frames de transcription et retourne sentiment, urgence, cartes conseiller, garde-fous conformité et décision de réponse vocale autonome.

Endpoints principaux :

- `POST /api/voice-assist/sessions` : créer une session d'appel.
- `POST /api/voice-assist/analyze-frame` : analyser un tour de parole transcrit.
- `GET /api/voice-assist/playbooks` : récupérer les modes advisor copilot, hybrid triage, autonomous voice agent.
- `WS /ws/voice-assist` : streaming transcript -> décisions temps réel.

Principe de sécurité : Sofia ne répond seule au téléphone que sur FAQ/triage faible risque. Tout cas individuel, litigieux, financier, prévoyance sensible, montant exact ou sentiment critique doit être transféré à un humain.


## Patch Akio + Arthus Enterprise Copilot

Le projet contient maintenant une couche d'intégration entreprise explicite pour transformer Sofia en copilote conseiller Akio sécurisé par Arthus :

- `src/integrations/akio/` : mapper canonique Akio, cartes conseiller, commandes idempotentes, webhook preview sans effet de bord.
- `src/integrations/arthus/` : allow-list d'opérations Oracle, rejet du SQL libre, contrat d'access service et mock pilote.
- `src/domain/safety_gate.py` : décision `allow`, `advisor_only`, `human_review_required` ou `block`.
- `src/domain/golden_scenarios.py` : 20 scénarios E2E pilote évaluables automatiquement.
- `database/arthus_ai_contract.sql` : vues minimisées, table d'audit et package `PKG_SOFIA_AI`.

Endpoints utiles :

- `POST /api/akio/webhook/preview` : simuler un événement Akio et récupérer décision Sofia + commandes cockpit.
- `POST /api/akio/normalize` : tester uniquement le mapping canonique Akio.
- `GET /api/sofia-enterprise/golden-scenarios` : lister le golden dataset.
- `GET /api/sofia-enterprise/golden-scenarios/evaluate` : vérifier les 20 scénarios pilote.
- `GET /api/sofia-enterprise/decisions/{decision_id}/safety-gate` : relire la décision de garde-fou.

Validation locale du patch :

```bash
python -m compileall -q src tests
python -m pytest -q
# 119 passed, 4 warnings
```

Détail : `docs/SOFIA_AKIO_ARTHUS_EXECUTION_PATCH.md`.
