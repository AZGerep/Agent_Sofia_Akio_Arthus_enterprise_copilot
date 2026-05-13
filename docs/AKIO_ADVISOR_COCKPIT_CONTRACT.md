# Akio Advisor Cockpit Contract

## Inputs expected from Akio

```json
{
  "id": "CALL-100",
  "channel": "voice",
  "external_customer_ref": "opaque-member-ref",
  "queue": "sante",
  "agent_id": "advisor-ref",
  "transcript": "Client transcript or email/chat body",
  "metadata": {
    "ivr": "1",
    "direction": "inbound",
    "locale": "fr-FR"
  }
}
```

Do not send raw phone numbers, clear email addresses, NIR, IBAN or postal address to Sofia. Use opaque references.

## Commands Sofia returns for Akio

- `tag_interaction`
- `attach_sofia_summary`
- `raise_priority_or_transfer`
- `mark_call_for_quality_review`
- `display_advisor_cards`
- `attach_response_draft`
- `create_human_review_task`

## Advisor card types

- empathy
- compliance
- next_question
- arthus_lookup
- answer_guidance
- handoff
- knowledge

## Akio UI behavior

- Show empathy/compliance cards first.
- Keep answer drafts editable by the advisor.
- Never auto-send a blocked customer response.
- Create a visible review task when `human_review.required=true`.
- Attach the final human review outcome to the interaction history.
