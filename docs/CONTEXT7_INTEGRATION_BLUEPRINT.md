# Sofia — Context7/MCP Integration Blueprint

## Verdict senior

Sofia ne doit pas être branchée partout comme un chatbot magique. Elle doit être intégrée par **patterns contrôlés**. Chaque intégration doit annoncer : consommateur, mode d'appel, sens des données, droit d'écriture, garde humaine, mode d'échec et première étape testable.

Le code ajoute maintenant un moteur déterministe : `src/domain/integration_blueprint.py`.

Il expose 10 patterns d'imbrication :

1. `api_gateway_chat` — Sofia comme API métier synchrone.
2. `akio_agent_assist_sidecar` — Sofia en copilote conseiller omnicanal.
3. `rag_contract_qa_service` — Sofia comme Q/R documentaire contractuelle.
4. `human_review_queue` — Sofia comme triage + validation humaine.
5. `workflow_orchestrator` — Sofia comme orchestrateur LangGraph d'actions métier.
6. `mcp_tool_resource_server` — Sofia comme serveur MCP de tools/resources/prompts.
7. `foundry_managed_agent` — Sofia comme agent managé Azure AI Foundry.
8. `batch_backoffice_intelligence` — Sofia comme moteur batch back-office.
9. `analytics_evaluation_loop` — Sofia comme boucle d'évaluation continue.
10. `privacy_compliance_gateway` — Sofia comme frontière conformité/confidentialité.

## Ce qu'il faut faire maintenant

### Phase 1 — Sans connecteur, propre

- Garder Sofia en **read-only** côté API et RAG.
- Exposer `/api/integration/patterns` pour rendre l'architecture explicite.
- Exposer `/api/integration/recommendation` pour recommander un mode d'intégration selon un cas d'usage.
- Forcer `human_review_queue` pour les cas individuels, réclamations, montants exacts, invalidité/décès, arbitrage/conseil financier.
- Construire un dataset golden : Santé, Prévoyance, Retraite, Réclamation, Dossier individuel.

### Phase 2 — Avec connecteurs read-only

- Brancher Azure AI Search pour le RAG contractuel.
- Brancher Akio en sidecar conseiller, uniquement en proposition non envoyée.
- Brancher Arthus uniquement en lecture pour statut de dossier.
- Interdire toute écriture directe.

### Phase 3 — Avec actions contrôlées

- Ajouter LangGraph checkpointing durable.
- Ajouter des tool policies : `read`, `draft`, `write_requires_approval`.
- Ajouter idempotency key sur toute action.
- Ajouter revue humaine avant chaque action externe.
- Ajouter traces OpenTelemetry + dashboard qualité/coût.

## Règles non négociables

- Sofia n'est jamais le système de record.
- Aucun montant/remboursement/statut individuel ne doit être confirmé sans source système.
- Toute action qui modifie un dossier doit passer par une policy tool + approbation.
- Toute intégration doit avoir un failure mode sûr.
- Tout log doit être PII-safe.
- Le RAG doit citer ses sources ou refuser de conclure.

## Endpoints ajoutés

### Lister les patterns

```http
GET /api/integration/patterns
```

### Recommander l'imbrication

```http
POST /api/integration/recommendation
Content-Type: application/json

{
  "use_case": "Un conseiller veut répondre à une question sur garantie optique avec source contractuelle.",
  "channels": ["back-office", "portail conseiller"],
  "systems": ["Azure AI Search", "SharePoint"],
  "needs_realtime": true,
  "writes_allowed": false,
  "has_human_review": true,
  "maturity": "staging",
  "top_k": 3
}
```

## Fichiers modifiés

- `src/domain/integration_blueprint.py`
- `src/domain/__init__.py`
- `src/api/main.py`
- `tests/test_integration_blueprint.py`
- `docs/CONTEXT7_INTEGRATION_BLUEPRINT.md`

## Tests

```bash
python -m compileall -q src tests
python -m pytest -q
```

Résultat au moment du patch : `86 passed, 4 warnings`.
