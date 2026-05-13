# Sofia Functional Upgrade Report — Business Core Hardening

Date: 2026-05-11
Scope requested: ignore external connectors for now; make the agent answer the stated GEREP needs outside connector integration.

## Brutal verdict before patch

The previous project looked like an enterprise skeleton, not a usable métier agent:

- routing was mostly keyword/metadata switching;
- offline/dev mode returned a useless “Azure OpenAI not configured” response;
- the RAG path collapsed to empty context when the primary vector store was unavailable;
- health/retirement experts instantiated Azure clients too early;
- escalation/human-review decisions were not first-class business outputs;
- API responses hid key operational diagnostics from clients;
- one ingestion path imported a non-existing `memory` symbol;
- document markdown extraction returned the full dict instead of markdown text;
- optional LangChain/LangGraph imports made deterministic business tests impossible in lightweight audit environments.

That is not production behavior. That is demo glue.

## What was implemented

### 1. Deterministic business intelligence layer

New package: `src/domain/`

Added:

- `BusinessRoute`: `health`, `retirement`, `general`, `blocked`, `degrade`;
- `BusinessClassification` with route, intent, confidence, entities, risk flags, escalation and suggested actions;
- deterministic French normalization and tokenization;
- entity extraction for dossier IDs, postal codes, euro amounts and percentages;
- risk detection for sensitive cases, personal data, individual dossiers, exact benefit requests and regulated financial advice;
- escalation decisions with target queues: `backoffice`, `expert_backoffice`, `retirement_advisor`, `claims_or_complaints`, `front_office`.

Result: Sofia now knows *why* she routes a user to Santé, Retraite/Prévoyance or General, instead of blindly guessing.

### 2. Local knowledge base fallback

New module: `src/domain/knowledge_base.py`

Added a source-aware local lexical knowledge base for:

- health reimbursements;
- optique/dentaire/hospitalisation;
- prévoyance collective;
- retirement/arbitrage simulations;
- escalation/human review rules.

This is not meant to replace Azure AI Search. It is a deterministic fallback for dev/staging/degraded mode so Sofia remains useful and testable without external connectors.

### 3. Safe business answer composer

New module: `src/domain/response_builder.py`

Added:

- structured safe answer generation;
- source extraction from `[Source: ...]` markers;
- grounding scoring;
- detection of risky uncited promises such as exact reimbursement guarantees;
- automatic prudence note for under-grounded or sensitive answers.

Result: without Azure OpenAI, Sofia no longer says “model not configured”. She gives a careful, useful, métier-safe response.

### 4. Cognitive hub upgraded

Updated: `src/agents/cognitive_hub.py`

Changes:

- routing now delegates to `classify_business_query`;
- graph state now carries `classification`, `retrieval_diagnostics`, and `groundedness`;
- RAG now tries primary vector store, then local knowledge fallback;
- retrieval diagnostics include backend, sources, source count and confidence;
- generation prompts now include classification and explicit contractual safety constraints;
- deterministic generation fallback produces actual métier answers;
- `waiting_for_approval` is now set when business escalation is required, not only when security blocks;
- added lightweight fallback runner when LangGraph is not installed, so deterministic tests still run.

### 5. Expert agents upgraded

Updated:

- `src/agents/experts/health_expert.py`
- `src/agents/experts/retirement_expert.py`

Changes:

- Azure model clients are lazy, not created at expert construction time;
- experts can answer safely without Azure in development;
- prompts now explicitly prohibit definitive contract promises without sources;
- retirement expert escalates financial decisions and sensitive prévoyance cases;
- health expert escalates individual reimbursements and exact benefit confirmations.

### 6. API enriched

Updated: `src/api/main.py`

`/chat` response now returns:

- `classification`;
- `retrieval_diagnostics`;
- `groundedness`;
- citations and status as before.

This is critical for a front-office/omnichannel product. The caller can now see whether Sofia is confident, under-grounded, or requires a human.

### 7. Compatibility boundary

New module: `src/utils/langchain_compat.py`

Purpose:

- centralize optional LangChain/LangGraph/LangChain OpenAI imports;
- allow business-core tests to run in a lightweight environment;
- avoid random import explosions during audits.

Production still uses the real dependencies when installed.

### 8. Bug fixes

Fixed:

- `src/utils/rag_ingestion.py` imported missing `memory`; now uses `get_memory()`;
- `src/utils/document_processor.py::extract_to_markdown()` now returns markdown string, not the whole processing dict;
- `src/utils/reranker.py` no longer tries LLM reranking when OpenAI/LangChain is not configured; it uses deterministic fallback scoring;
- `src/utils/metrics.py` no longer logs a full exception when optional Azure Monitor dependencies are absent locally.

## New tests

Added:

- `tests/test_business_intelligence.py`
- `tests/test_agent_business_flow.py`

Coverage added for:

- Santé routing;
- Retraite/Prévoyance routing;
- metadata override;
- local knowledge retrieval;
- safe answer composition;
- grounding risk detection;
- offline end-to-end Sofia answer flow;
- human review flag for sensitive prévoyance cases.

Validation result:

```text
python -m compileall -q src tests scripts
python -m pytest -q

82 passed, 4 warnings
```

## What Sofia can do now, without connectors

She can now:

- understand whether a question is Santé, Retraite/Prévoyance or general;
- identify common intents: claim status, coverage explanation, partner network, document search, retirement projection, arbitrage, beneficiary update, complaint, human handoff;
- extract operational entities;
- retrieve fallback métier context;
- answer safely with citations when context exists;
- refuse to invent exact reimbursements or guarantees;
- mark cases for back-office/human approval;
- expose diagnostics to the API caller.

## What is still not done by design

Per instruction, connectors were ignored. Therefore, Sofia still does not yet perform true live actions against:

- Akio;
- Arthus / Oracle;
- Fabric;
- Azure AI Search production index;
- Key Vault-backed secrets;
- CRM/dossier systems.

Those are the next integration hardening step.

## Production stance

This patch moves Sofia from “enterprise skeleton” to “usable métier-core agent”.

Still **NO-GO for full production** until real connector integration and E2E validation are complete.

But for a serious staging/demo with deterministic métier behavior: **GO**.
