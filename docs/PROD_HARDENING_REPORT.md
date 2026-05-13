# Agent Sofia — Production Hardening Report

## Verdict after patch

This branch is hardened from prototype-grade toward enterprise production readiness. The patch removes several production illusions: silent mocks, fake GDPR success, fail-open guardrails, broken LangGraph state usage, weak auth, non-reproducible packaging, and incomplete CI gates.

It is still not deployable to a real enterprise tenant until the production secrets, Entra app registration, Azure resources, and real connector contracts are supplied and validated in staging.

## Critical fixes delivered

### Agent core
- Replaced the mixed Pydantic/dict LangGraph state with a `TypedDict` state compatible with LangGraph reducers.
- Rebuilt the graph flow to avoid ambiguous loops.
- Switched chat usage to `AzureChatOpenAI` instead of `AzureOpenAI` for chat/tool-calling compatibility.
- Added deterministic routing for health, retirement and general flows.
- Added safe degradation paths outside production only.

### Security
- Added centralized `Settings` with strict production startup validation.
- Added API authentication middleware support:
  - `AUTH_MODE=api_key` for pilot/API Management-backed deployments.
  - `AUTH_MODE=entra_jwt` for Microsoft Entra JWT validation.
- Added role guard utilities and protected sensitive endpoints.
- Added rate limiting, correlation IDs and security headers.
- GDPR export/delete now requires an admin/privacy/DPO role.

### Guardrails and PII
- Guardrails now fail closed in production when safety dependencies are unavailable.
- Added regex-first jailbreak detection with English/French injection patterns.
- Added Content Safety auditor integration with safe local fallback and strict production mode.
- PII scrubber now masks French NIR, SSN, phone, IBAN, email and card numbers before external service calls.
- PII error path no longer returns raw text when Azure Text Analytics fails.

### Connectors
- Production mock mode is forbidden by config.
- Akio, Arthus and Fabric connectors no longer silently fallback to mocks in production.
- Fabric feedback writes are disabled unless explicitly enabled, preventing fake persistence claims.

### GDPR / persistence
- Replaced fake GDPR endpoints with file-backed user data export/delete operations.
- Added conversation and feedback store abstraction for local/staging operation.
- Conversations are stored by hashed user identifier.

### API
- Replaced the API gateway with a hardened FastAPI app.
- Singleton hub lifecycle is created at startup.
- `/chat` is authenticated and rate limited.
- Metrics/review/admin paths are protected.
- WebSocket access is no longer openly exposed in auth-required modes.

### Infra and delivery
- Rewrote `infra/main.bicep` into a deployable baseline with:
  - Log Analytics
  - Application Insights
  - User-assigned managed identity
  - Key Vault with RBAC
  - Redis
  - Azure OpenAI account
  - Linux Web App for container deployment
- Rewrote `Dockerfile` as a non-root multi-stage production image.
- Added a strict `.dockerignore` to exclude venvs, caches and secrets.
- Rewrote Azure DevOps pipeline with:
  - dependency install
  - compile check
  - ruff
  - bandit
  - pip-audit non-blocking report
  - pytest with coverage threshold
  - bicep build
  - immutable Docker tags
  - staging smoke test

## Validation performed in this sandbox

Commands executed:

```bash
python -m compileall -q src
python -m pytest -q
```

Result in this sandbox:

- Python compile check: **PASS**.
- Tests: **71 passed / 74 collected**.

Remaining local test failures are not runtime code syntax failures:

1. Two tests import `langgraph` directly from the test body. The sandbox environment does not have `langgraph` installed, while `requirements.txt` does include it.
2. One legacy guardrail test expects `SofiaGuardrail()` to raise immediately when Azure OpenAI env vars are missing. This behavior was intentionally changed: outside production, the guardrail can initialize without Azure OpenAI to support local/dev tests; in production, missing configuration is blocked at application startup by `Settings.validate_for_startup()`.

## Required before real production deployment

### Mandatory tenant work
- Create/validate Microsoft Entra application registration.
- Decide final auth mode: `entra_jwt` is recommended for enterprise production.
- Assign app roles: `user`, `reviewer`, `ops`, `privacy`, `dpo`, `admin`.
- Configure real `ENTRA_TENANT_ID`, `ENTRA_AUDIENCE`, and issuer.

### Mandatory secrets/config
Set production values for:

- `ENVIRONMENT=production`
- `AUTH_MODE=entra_jwt` or `api_key`
- `AZURE_OPENAI_ENDPOINT`
- `AZURE_OPENAI_API_KEY` or managed identity implementation
- `AZURE_OPENAI_DEPLOYMENT_NAME`
- `AZURE_EMBEDDING_DEPLOYMENT`
- `AZURE_CONTENT_SAFETY_ENDPOINT`
- Redis host/password or managed identity equivalent
- Real Akio/Arthus/Fabric connector credentials
- `ALLOW_MOCKS=false`
- `USE_MOCK_CONNECTORS=false`
- `ALLOW_DEV_FALLBACKS=false`

### Mandatory integration work
- Replace file-backed conversation/feedback store with enterprise storage for production: Azure SQL, PostgreSQL, Cosmos DB or equivalent.
- Implement real Fabric write/read contract where the connector currently raises `NotImplementedError` in non-mock mode.
- Implement real Akio and Arthus API contracts if endpoint details differ from the current assumptions.
- Add Azure Monitor dashboards and alert rules after real deployment.
- Run staging smoke tests against real endpoints and real identity provider.

## Production gate recommendation

The patched project is now much closer to an enterprise baseline, but the correct gate is:

- Internal demo: **GO**
- Technical staging with real secrets: **GO after environment config**
- Client-facing production: **NO-GO until real connectors and persistent store are validated**

Do not re-enable mocks in production. Do not make GDPR endpoints return success unless the configured persistent stores are actually included in export/delete workflows.
