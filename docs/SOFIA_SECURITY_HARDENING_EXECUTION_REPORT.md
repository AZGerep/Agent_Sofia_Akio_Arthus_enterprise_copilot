# Sofia security hardening execution report

## Scope

This patch executes the 1-to-8 hardening plan on the Sofia core while keeping real Akio, Arthus and Fabric connectors out of scope.

The target operating model remains:

```text
Akio capte l'interaction.
Arthus confirme la vérité.
Sofia comprend, conseille, sécurise et trace.
L'humain valide dès que le risque augmente.
```

## Implemented patches

### 1. Azure OpenAI Managed Identity alignment

Added `src/infrastructure/azure_openai_factory.py`.

The runtime now has one OpenAI construction path supporting:

- Managed Identity / Microsoft Entra token provider;
- API key only when explicitly configured;
- health probe that no longer requires `AZURE_OPENAI_API_KEY` when Managed Identity is enabled.

Updated impacted modules:

- `src/agents/cognitive_hub.py`
- `src/agents/experts/health_expert.py`
- `src/agents/experts/retirement_expert.py`
- `src/utils/guardrails.py`
- `src/utils/reranker.py`
- `src/utils/vector_store.py`
- `src/utils/semantic_cache.py`
- `src/services/feedback_labeler.py`
- `src/api/health.py`

### 2. Redaction before persistence

Added `src/domain/privacy_redaction.py`.

Server persistence now stores redacted/minimized decisions. Raw transcript, phone, email, case id and Arthus-like raw values are converted into preview/hash form before persistence.

### 3. Tamper-evident audit

Added `src/infrastructure/audit_store.py`.

Audit is now HMAC hash-chain based with verification support. The local implementation is still not a replacement for immutable cloud storage, but it is tamper-evident and ready to be swapped behind the same contract.

### 4. Human review lifecycle

Added `src/domain/human_review_lifecycle.py`.

Human review is now server-side lifecycle controlled. Public payloads can no longer submit `reviewer_id`; the reviewer is derived from `auth.subject`. Replay/double terminal decisions are blocked.

### 5. Business-scoped RBAC / ownership

Added `src/domain/access_policy.py`.

Stored decisions now include an `access_scope` with tenant, owner hash, Akio queue, business domain, customer hash, roles and allowed queues. Read/quality/review access is checked against this scope.

### 6. Semantic cache safety

Added `src/domain/cache_policy.py`.

Semantic cache is now fail-closed by default for risky interactions. Reimbursement status, claim status, complaints, Arthus facts, PII, human review, non-low risk and non-generic audiences are not cached.

### 7. Honest readiness

Updated `/health/readiness`.

The service now reports `not_prod_ready` when real Akio connector, real Arthus connector, durable immutable audit or DPO/security/business validation are missing. In production this returns HTTP 503.

### 8. Clean release packaging

Added `scripts/build_release_artifact.py`.

The release builder excludes `.env`, `.coverage`, `coverage.xml`, `__pycache__`, `.pyc`, pytest cache and local data. It also writes `RELEASE_MANIFEST.json` and `SHA256SUMS.txt`.

## Validation

Executed locally:

```text
python -m compileall -q src tests scripts
python -m pytest -q
python -m pytest --cov=src --cov-report=term-missing --cov-fail-under=60 -q
```

Results:

```text
113 passed, 4 warnings
Coverage: 66.27%
```

`ruff` was not executed locally because the module is not installed in the runtime. The Azure pipeline may still install and execute it.

## Production truth

This patch makes the Sofia core much stronger, safer and more honest. It does not make the complete GEREP production system ready by itself because real Akio and Arthus connectors remain intentionally out of scope.

Correct status after this patch:

```text
Core hardening: much improved
Staging core: yes
Full production with Akio/Arthus: no, until real connectors and immutable storage are validated
```
