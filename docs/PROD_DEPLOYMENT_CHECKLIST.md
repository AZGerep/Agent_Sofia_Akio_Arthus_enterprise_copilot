# Agent Sofia — Production Deployment Checklist

## Gate 0 — No fake production

- [ ] `ENVIRONMENT=production`
- [ ] `AUTH_MODE=entra_jwt` or `AUTH_MODE=api_key` behind APIM only
- [ ] `ALLOW_MOCKS=false`
- [ ] `USE_MOCK_CONNECTORS=false`
- [ ] `ALLOW_DEV_FALLBACKS=false`
- [ ] `EXPOSE_API_DOCS=false`
- [ ] `ALLOW_QUERY_AUTH_TOKEN=false`
- [ ] `REQUIRE_KEY_VAULT=true`
- [ ] `VECTOR_STORE_TYPE=AZURE_SEARCH`
- [ ] `SOFIA_DATA_DIR` not under `/tmp`

## Gate 1 — Security

- [ ] Entra JWT tenant/audience/issuer configured and tested
- [ ] CORS restricted to real front origins
- [ ] API keys, if used, at least 32 chars and rotated
- [ ] Key Vault access through managed identity
- [ ] No secret in repository, pipeline variables, or logs
- [ ] Redis private endpoint/TLS/password enabled
- [ ] Deep health endpoint restricted to admin/ops

## Gate 2 — Azure resources

- [ ] Azure OpenAI deployment exists
- [ ] Embedding deployment exists
- [ ] Azure AI Search index created and schema validated
- [ ] Key Vault secrets present
- [ ] Fabric workspace/lakehouse IDs configured
- [ ] App Service managed identity has minimum RBAC
- [ ] Application Insights connected

## Gate 3 — CI quality

- [ ] `python -m compileall src tests scripts`
- [ ] `pytest -q`
- [ ] `ruff check src tests --select E,F,I --ignore E501`
- [ ] `bandit -r src -ll`
- [ ] `pip-audit -r requirements.txt`
- [ ] `az bicep build --file infra/main.bicep`
- [ ] Docker image builds without root runtime
- [ ] Image pushed with immutable tag

## Gate 4 — Runtime validation

- [ ] `/health/liveness` returns 200
- [ ] `/health/readiness` returns ready
- [ ] `/health/deep` works only with admin/ops auth
- [ ] Chat endpoint rejects unauthenticated requests
- [ ] SSE rejects unauthenticated requests
- [ ] WebSocket rejects query tokens in production
- [ ] RAG returns citations from Azure AI Search
- [ ] Guardrails block jailbreak attempts
- [ ] Uploads above `MAX_UPLOAD_BYTES` rejected
- [ ] Smoke test passes against staging URL
- [ ] E2E Golden Scenarios validation passes (tests 20 pilot interactions)

## Gate 5 — Operations

- [ ] App Insights dashboard exists
- [ ] Alert on 5xx rate
- [ ] Alert on p95 latency
- [ ] Alert on cost threshold
- [ ] Alert on Key Vault failures
- [ ] Alert on Azure AI Search failures
- [ ] Incident runbook exists
- [ ] Rollback procedure tested
- [ ] Backup/retention policy validated
