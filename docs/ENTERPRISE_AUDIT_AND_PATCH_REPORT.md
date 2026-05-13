# Agent Sofia — Enterprise Audit & Patch Report

**Auditeur:** senior IA/backend, posture “ruthless prod gate”  
**Date:** 2026-05-11  
**Entrée auditée:** `Agent_Sofia_enterprise_ready (1).zip`  
**Verdict initial:** **NO-GO production**. Le projet portait le mot “enterprise ready”, mais plusieurs chemins critiques prouvaient l’inverse.

## Verdict après patch

**Statut recommandé:** **GO staging contrôlée**, **NO-GO production complète** tant que les points restants P0/P1 ne sont pas fermés avec de vraies ressources Azure.

Le code est nettement durci : l’application compile, la suite de tests passe, les endpoints critiques sont mieux protégés, les fallbacks dangereux sont verrouillés en production, les erreurs ne bavent plus autant vers les clients, et le conteneur dispose enfin d’un healthcheck cohérent.

Mais une prod entreprise ne se déclare pas avec un ZIP vert : elle se prouve avec des connecteurs réels, des secrets Key Vault, Azure AI Search réel, tests E2E sur l’environnement cible, scan CVE bloquant, et preuve de déploiement.

## Résultat des validations locales

Commande exécutée :

```bash
python -m compileall -q src tests scripts
python -m pytest -q
```

Résultat :

```text
74 passed, 4 warnings in 4.73s
```

Avertissement : les 4 warnings viennent de tests utilisant encore une configuration Pydantic v2 dépréciée (`class Config`). Ce n’est pas un blocage immédiat, mais c’est de la dette à nettoyer avant upgrade Pydantic v3.

## P0 corrigés

### 1. Healthcheck Docker cassé

**Avant :** le Dockerfile vérifiait `/health/liveness`, mais `src/api/main.py` n’enregistrait pas le router `health.py`. Le conteneur pouvait donc se déclarer malade alors que l’API semblait démarrer.

**Patch :** `src/api/main.py` inclut maintenant `health.router`.

### 2. Documentation OpenAPI exposable en production

**Avant :** `/docs`, `/redoc` et `/openapi.json` étaient exposés par défaut.

**Patch :** exposition conditionnée par `EXPOSE_API_DOCS`; validation de démarrage bloque cette exposition en production.

### 3. Auth SSE/WebSocket insuffisante

**Avant :**
- endpoint SSE chat accessible sans vraie auth ;
- WebSocket acceptait des tokens/API keys en query string ;
- en mode `entra_jwt`, la simple présence d’un header Authorization pouvait suffire côté WS.

**Patch :**
- SSE protégé par `require_auth` ;
- WebSocket passe par `authenticate_websocket_headers` ;
- API key en query string interdite en production ;
- JWT Entra validé réellement via JWKS quand `AUTH_MODE=entra_jwt`.

### 4. Production permissive par défaut

**Avant :** la configuration permettait mocks, fallbacks, secrets manquants, CORS faible, docs exposées, salt faible, et stockage local volatile.

**Patch :** `Settings.validate_for_startup()` bloque maintenant en production :
- `AUTH_MODE=disabled` ;
- API keys manquantes/faibles ;
- Entra JWT incomplet ;
- mocks/fallbacks dev actifs ;
- Azure OpenAI manquant ;
- Key Vault non requis/manquant ;
- OpenAPI exposé ;
- CORS vide ou wildcard ;
- salt utilisateur faible/par défaut ;
- `SOFIA_DATA_DIR` sous `/tmp`.

### 5. Key Vault fail-open

**Avant :** les secrets pouvaient retomber silencieusement sur des valeurs par défaut.

**Patch :** `src/utils/azure_secrets.py` devient fail-closed si `REQUIRE_KEY_VAULT=true`. Les erreurs d’auth/vault/secret ne sont plus masquées en production.

### 6. RAG local FAISS utilisable silencieusement en production

**Avant :** Azure AI Search était déclaré mais non réellement utilisé ; le code pouvait retomber sur FAISS local et renvoyer vide sans bruit.

**Patch :**
- `vector_store.search()` et `add_documents()` forcent l’initialisation ;
- FAISS local interdit en production ;
- Azure AI Search requis/configuré pour prod ;
- logs de recherche hashés, pas de requêtes brutes.

### 7. Fuite d’erreurs techniques vers client/API

**Avant :** plusieurs chemins renvoyaient `str(e)` ou loggaient des payloads bruts.

**Patch :** erreurs normalisées : `orchestration_error`, `fabric_rest_call_failed`, `fabric_sql_execution_failed`, `evaluation_failed`, etc. Les logs gardent l’exception côté serveur sans l’exposer au client.

### 8. Upload multimodal fragile

**Avant :** erreurs HTTP réemballées en 500, exceptions brutes, taille de certains fichiers non contrôlée dans le endpoint combiné.

**Patch :**
- taille upload contrôlée via `MAX_UPLOAD_BYTES` ;
- `HTTPException` conservée correctement ;
- transcription vocale non configurée renvoie un code propre ;
- réponse utilisateur générique en cas de panne hub.

### 9. Conversation store trop dangereux

**Avant :** corruption JSON avalée silencieusement avec `{}` ; risque de perte de contexte sans alerte.

**Patch :** corruption mise en quarantaine (`.corrupt.<timestamp>`) et exception dédiée `StoreCorruptionError`.

### 10. Docker Compose non prod-like

**Avant :** Redis exposé au host, pas de healthcheck API, stockage non suffisamment explicite.

**Patch :**
- Redis non exposé publiquement ;
- healthcheck API ;
- volumes persistants ;
- dépendance API sur Redis healthy ;
- `SOFIA_DATA_DIR=/data/agent-sofia`.

## P1 corrigés

- Logs RAG/reranker/search ne sortent plus les requêtes brutes.
- `FabricClient` retourne des erreurs propres et ferme les curseurs/connexions SQL.
- `feedback_labeler` n’utilise plus un mock silencieux en production après échec LLM.
- `document_processor` ne simule plus une transcription audio bidon.
- `mcp/server.py` évite les détails d’exception dans les réponses tools.
- `docker-compose.yml`, `.env.example`, `Dockerfile`, `azure-pipelines.yml` durcis.
- Pipeline CI : `pip-audit` n’est plus ignoré avec `|| true`.

## Fichiers modifiés

- `.env.example`
- `Dockerfile`
- `azure-pipelines.yml`
- `docker-compose.yml`
- `src/api/main.py`
- `src/api/health.py`
- `src/api/realtime.py`
- `src/api/multimodal.py`
- `src/utils/config.py`
- `src/utils/security.py`
- `src/utils/guardrails.py`
- `src/utils/azure_secrets.py`
- `src/utils/vector_store.py`
- `src/utils/conversation_store.py`
- `src/utils/document_processor.py`
- `src/utils/reranker.py`
- `src/utils/rag_ingestion.py`
- `src/utils/eval_pipeline.py`
- `src/utils/logging_config.py`
- `src/utils/metrics.py`
- `src/utils/resilience.py`
- `src/utils/anonymization.py`
- `src/utils/context_pruner.py`
- `src/utils/event_bus.py`
- `src/agents/cognitive_hub.py`
- `src/agents/subgraphs/search_hub.py`
- `src/agents/plugins/__init__.py`
- `src/mcp/fabric_client.py`
- `src/mcp/server.py`
- `src/mcp_connectors/base.py`
- `src/mcp_connectors/akio.py`
- `src/mcp_connectors/arthus.py`
- `src/mcp_connectors/fabric.py`
- `src/connectors/media_gateway.py`
- `src/connectors/telephony.py`
- `src/services/feedback_labeler.py`
- `tests/test_cognitive_hub.py`
- `tests/test_guardrails.py`

## Restes à fermer avant production réelle

### P0 — Connecteurs réels incomplets

Certains connecteurs restent partiellement non implémentés ou dépendants d’environnements réels non disponibles localement : Fabric write/read, Akio, Arthus, SQL endpoint Fabric, Azure AI Search index réel. Sans test E2E sur ces ressources, la prod complète est une fiction.

### P0 — Validation Azure non exécutée ici

Je n’ai pas pu valider :
- build Docker complet avec téléchargement des dépendances ;
- `az bicep build` ;
- `pip-audit` réel ;
- `bandit` ;
- `ruff` ;
- smoke test sur App Service.

Le pipeline les déclenche maintenant, mais l’environnement local fourni ne contient pas ces outils/dépendances.

### P1 — Dépendances anciennes

Plusieurs packages sont anciens (`openai==1.3.0`, `langchain==0.1.0`, `fastapi==0.104.0`, etc.). Je n’ai pas fait d’upgrade majeur aveugle parce que cela casse souvent LangChain/LangGraph. La bonne pratique est : branche dédiée, lockfile, tests E2E, puis upgrade contrôlé.

### P1 — Stockage conversationnel encore trop simple

Le store JSON durci est acceptable pour un pilote, pas pour HA/multi-instance. Pour prod : Cosmos DB, PostgreSQL, Redis durable, ou autre store transactionnel avec TTL, chiffrement, sauvegarde, et stratégie RGPD.

### P1 — Observabilité pas encore complète

Les métriques existent, mais il faut :
- dashboards App Insights/Grafana ;
- alertes P95/P99 latence ;
- alertes taux d’erreur ;
- alertes coût ;
- corrélation `thread_id`/`request_id` sans PII ;
- runbook incident.

## Configuration minimale production attendue

Exemple de posture prod :

```env
ENVIRONMENT=production
AUTH_MODE=entra_jwt
ENTRA_TENANT_ID=<tenant-id>
ENTRA_AUDIENCE=<api-app-id-uri-or-client-id>
ENTRA_ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0
CORS_ORIGINS=https://<front-prod>

ALLOW_MOCKS=false
USE_MOCK_CONNECTORS=false
ALLOW_DEV_FALLBACKS=false
EXPOSE_API_DOCS=false
ALLOW_QUERY_AUTH_TOKEN=false

KEY_VAULT_URL=https://<vault>.vault.azure.net/
REQUIRE_KEY_VAULT=true

AZURE_OPENAI_ENDPOINT=https://<aoai>.openai.azure.com/
AZURE_OPENAI_API_KEY=<from-key-vault-or-app-setting>
AZURE_OPENAI_DEPLOYMENT_NAME=<deployment>
AZURE_EMBEDDING_DEPLOYMENT=<embedding-deployment>

VECTOR_STORE_TYPE=AZURE_SEARCH
AZURE_SEARCH_ENDPOINT=https://<search>.search.windows.net
AZURE_SEARCH_API_KEY=<from-key-vault-or-app-setting>
AZURE_SEARCH_INDEX_NAME=sofia-knowledge

SOFIA_DATA_DIR=/data/agent-sofia
USER_HASH_SALT=<random-64-chars-min>
REDIS_HOST=<private-redis-host>
REDIS_SSL=true
REDIS_PASSWORD=<secret>
```

## Conclusion dure

Le ZIP initial n’était pas enterprise-ready. Il avait une façade sérieuse, mais les vrais signaux prod étaient mauvais : auth trop molle, fallbacks silencieux, healthcheck cassé, RAG prod factice, erreurs brutes, secrets trop permissifs, et tests pas alignés avec le runtime.

Le patch le rend beaucoup plus propre et défendable pour une staging. Pour la production entreprise, il faut maintenant brancher les vraies ressources Azure et faire passer la CI/CD complète avec scans bloquants, E2E, smoke test, et validation infra.
