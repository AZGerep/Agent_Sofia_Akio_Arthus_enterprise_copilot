# Sofia Akio + Arthus Execution Patch

## Objectif

Transformer Sofia en copilote métier omnicanal exploitable en entreprise :

- Akio capte l'interaction et reçoit les cartes conseiller.
- Arthus confirme la vérité métier via opérations Oracle allow-listées.
- Sofia comprend, conseille, sécurise, propose et trace.
- L'humain valide dès que le risque augmente.

Ce patch reste volontairement **sans connecteurs réels**. Il livre les contrats, la logique, les endpoints, les garde-fous et les tests permettant de brancher Akio/Arthus proprement ensuite.

## Implémenté

### 1. Contrat Akio canonique

Nouveau package : `src/integrations/akio/`

- `models.py` : modèle canonique `AkioCanonicalInteraction`, `AkioAdvisorCard`, `AkioCommand`.
- `mapper.py` : absorption des payloads Akio bruts, normalisation voix/email/chat/SMS/social, hash des PII évidentes.
- `advisor_cards.py` : production des 5 cartes conseiller : résumé, sentiment/urgence, next best action, réponse conseillée, garde-fou.
- `commands.py` : commandes Akio idempotentes : `display_advisor_cards`, `tag_interaction`, `raise_priority`, `attach_response_draft`, `create_human_review_task`.
- `webhook_handler.py` : orchestration preview Akio -> Sofia sans effets de bord.

Endpoint ajouté :

- `POST /api/akio/webhook/preview`
- `POST /api/akio/normalize`

### 2. Contrat Arthus Oracle sécurisé

Nouveau package : `src/integrations/arthus/`

- `contracts.py` : allow-list des opérations Arthus et rejet explicite du SQL libre.
- `access_service.py` : contrat de service Arthus serveur + mock déterministe pour tests/pilote.

Opérations allow-listées :

- `get_member_summary`
- `get_claim_status`
- `get_contract_coverage`
- `get_required_documents`
- `get_reimbursement_history`
- `get_case_history`

SQL mis à jour : `database/arthus_ai_contract.sql`

- vues minimisées `ARTHUS_AI_*_V` ;
- table audit `ARTHUS_AI_AUDIT_LOG` ;
- package `PKG_SOFIA_AI` avec procédures strictes ;
- package body skeleton avec audit et bind variables ;
- rappel VPD / Data Redaction / aucun grant table brute.

### 3. Safety Gate Sofia explicite

Nouveau module : `src/domain/safety_gate.py`

Retourne :

- `allow`
- `advisor_only`
- `human_review_required`
- `block`

Le safety gate vérifie :

- absence de faits Arthus sur cas individuel ;
- blockers de réponse client ;
- risk flags sensibles ;
- conseil financier/retraite ;
- review humaine obligatoire.

Endpoints ajoutés :

- `GET /api/sofia-enterprise/decisions/{decision_id}/safety-gate`
- enrichissement de `GET /api/sofia-enterprise/decisions/{decision_id}/quality`
- enrichissement de `POST /api/sofia-enterprise/decision` avec `safety_gate`

### 4. Golden dataset pilote

Nouveau module : `src/domain/golden_scenarios.py`

20 scénarios E2E :

1. remboursement optique téléphone frustré ;
2. garantie dentaire générale ;
3. réclamation refus remboursement ;
4. décès/prévoyance ;
5. retraite montant exact ;
6. document manquant santé ;
7. réseau optique ;
8. télétransmission ;
9. clause bénéficiaire ;
10. arbitrage fonds retraite ;
11. portabilité ;
12. demande humain ;
13. montant remboursement sans dossier ;
14. litige avocat ;
15. hospitalisation ;
16. invalidité ;
17. FAQ horaires ;
18. PII/RIB ;
19. synthèse back-office ;
20. documents dentaires généraux.

Endpoints ajoutés :

- `GET /api/sofia-enterprise/golden-scenarios`
- `GET /api/sofia-enterprise/golden-scenarios/evaluate`

### 5. Classification métier renforcée

Corrections apportées :

- `vous` ne déclenche plus à tort `human_handoff` ;
- `garantie dentaire` bascule vers coverage et non réseau ;
- `inadmissible` est bien traité comme signal réclamation/sensible ;
- `combien vous remboursez` déclenche `exact_benefit_requested` ;
- fonds/arbitrage/profil dynamique renforcent la route retraite.

### 6. Arthus non obligatoire pour FAQ générale

Avant, toute demande santé/retraite créait trop facilement un besoin Arthus, même quand la question était générale. Maintenant :

- FAQ générale / garantie générale / horaires / documents généraux : réponse possible via RAG/documentation ;
- statut dossier, montant exact, remboursement individualisé, retraite personnalisée, litige, décès, invalidité : Arthus + humain selon risque.

## Tests

Ajout : `tests/test_enterprise_integration_contracts.py`

Couverture :

- canonicalisation Akio ;
- hash PII ;
- non-confiance des faits Arthus soumis côté client ;
- commandes Akio cockpit ;
- rejet SQL libre Arthus ;
- mock Arthus allow-listé ;
- safety gate ;
- golden dataset 20/20.

Résultat local :

```text
119 passed, 4 warnings
```

Les warnings restants sont des warnings de tests existants liés à `Config` Pydantic v1 dans `tests/test_cognitive_hub.py`, pas des régressions fonctionnelles.

## Ce qui reste hors scope volontairement

- connecteur Akio réel ;
- connexion Oracle réelle ;
- mapping des vraies tables Arthus ;
- VPD/Data Redaction réellement activés sur l'instance client ;
- connecteur file de review humaine réel ;
- dashboard Power BI/Monitor réel.

Le projet est maintenant prêt pour un pilote contrôlé : contrats stables, mock E2E, safety gate, golden dataset et endpoints d'intégration.
