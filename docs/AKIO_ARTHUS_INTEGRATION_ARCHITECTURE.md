# Agent Sofia — Akio + Arthus Integration Architecture

## Senior verdict

Akio and Arthus must never be treated as two interchangeable connectors.

- **Akio** is the interaction layer: voice, email, chat, SMS, queue, transcript, contact history, advisor UI and wrap-up actions.
- **Arthus** is the business truth layer: member, policy, coverage, claim status, retirement/providence contract and case history.
- **Sofia** is the cognitive advisor layer: classification, sentiment, next-best-action, safe answer strategy and human escalation.

The critical rule is: **Sofia must not infer Arthus truth from Akio conversation text**.

## Implemented module

```text
src/domain/akio_arthus_context.py
src/api/akio_arthus.py
tests/test_akio_arthus_context.py
```

## Endpoint

```http
POST /api/akio-arthus/advisor-context
GET  /api/akio-arthus/playbooks
```

## Input contract

```json
{
  "akio_interaction": {
    "id": "CALL-42",
    "channel": "voice",
    "external_customer_ref": "adh-opaque-123",
    "transcript": "Je suis mécontent, où est mon remboursement dossier ABCD-12345 ?",
    "metadata": {
      "ivr": "1",
      "queue": "sante"
    }
  },
  "arthus_facts": []
}
```

## Output contract

Sofia returns:

- normalized Akio interaction;
- business classification;
- sentiment and urgency;
- Arthus lookup plan;
- missing identifiers;
- answer blockers;
- advisor tips;
- Akio action suggestions;
- safe answer strategy;
- `can_answer_now` boolean.

## Example business behavior

For a voice claim-status request without Arthus facts:

```json
{
  "can_answer_now": false,
  "safe_answer_strategy": "ask_identity_or_query_arthus_before_personalized_answer",
  "arthus_lookup_plan": {
    "verification_level": "standard",
    "answer_blockers": [
      "individual_case_requires_arthus_status"
    ]
  }
}
```

This is deliberate. Sofia should help the advisor, not hallucinate a reimbursement status.

## PII handling

The module hashes raw phone/email/customer references if they accidentally arrive in Akio payloads. The recommended production contract is still to send opaque external references only.

Never store raw phone number, email, NIR, IBAN or address inside Sofia session metadata.

## Playbooks implemented

1. Voice claim status.
2. Email coverage question.
3. Retirement/providence request.
4. Complaint/dispute.

## Production integration target

### Akio adapter

Responsibilities:

- receive webhook / interaction event;
- normalize channel and transcript;
- send opaque customer reference;
- receive Sofia advisor cards;
- show cards inside advisor UI or next to Akio;
- attach Sofia summary to interaction after call/email/chat.

### Arthus adapter

Responsibilities:

- execute allow-listed lookups only;
- return normalized business facts;
- never expose raw Oracle schema to the LLM;
- enforce identity verification before personal data;
- audit every read used for a client-facing answer.

### Sofia

Responsibilities:

- classify and risk-score;
- detect sentiment and frustration;
- build Arthus lookup plan;
- generate advisor tips;
- decide whether answer can be given now;
- escalate if facts, identity or authorization are missing.

## No-go rules

Sofia must refuse or escalate when:

- Arthus facts are missing for an individual case;
- exact reimbursement amount is requested without coverage facts;
- complaint/litigation signal appears;
- retirement/providence request becomes regulated financial advice;
- caller identity is not verified;
- sentiment urgency is high or critical.
