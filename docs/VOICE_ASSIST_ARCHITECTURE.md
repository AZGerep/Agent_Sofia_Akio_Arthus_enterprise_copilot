# Sofia Voice Assist Architecture

## Verdict senior

Sofia ne doit pas seulement être un chatbot. Pour GEREP, la bonne cible est un **agent vocal + copilote conseiller** :

1. **Téléphone / voix** : la voix entrante est captée par un provider téléphonie ou Akio.
2. **Transcription temps réel** : le provider convertit l'audio en texte et pousse des frames transcript à Sofia.
3. **Sofia Voice Assist** : Sofia analyse chaque tour de parole, détecte sentiment, risque, intention métier et propose des cartes conseiller.
4. **Mode autonome limité** : Sofia ne répond vocalement seule que pour des FAQ/triage faible risque.
5. **Human-in-the-loop obligatoire** : dossier individuel, litige, remboursement exact, prévoyance sensible, arbitrage financier ou sentiment critique sont transférés à un humain.

## Patterns d'imbrication

### 1. Advisor Copilot — mode recommandé pour démarrer

Le conseiller reste celui qui parle. Sofia écoute la transcription et pousse :

- sentiment client ;
- tension/frustration ;
- prochaine question utile ;
- phrase d'empathie ;
- garde-fou conformité ;
- source documentaire locale ;
- recommandation d'escalade.

C'est le mode le plus réaliste pour une première mise en production car il diminue le risque légal et opérationnel.

### 2. Hybrid Triage

Sofia peut poser une ou deux questions simples avant transfert : santé, retraite/prévoyance, dossier, document, conseiller.

Elle ne traite pas le fond du dossier. Elle qualifie et route.

### 3. Autonomous Voice Agent

Possible seulement pour FAQ faible risque, par exemple :

- expliquer la télétransmission ;
- expliquer le principe général d'une garantie ;
- orienter vers le bon service ;
- demander les éléments minimaux avant transfert.

Interdit sans validation humaine pour : montant exact, statut dossier, refus, invalidité, décès, litige, conseil financier, données personnelles sensibles.

## Endpoints ajoutés

```http
POST /api/voice-assist/sessions
POST /api/voice-assist/analyze-frame
GET  /api/voice-assist/sessions/{call_session_id}
DELETE /api/voice-assist/sessions/{call_session_id}
GET  /api/voice-assist/playbooks
WS   /ws/voice-assist
```

## Exemple de frame transcript

```json
{
  "call_session_id": "...",
  "sequence": 1,
  "speaker": "customer",
  "transcript": "Je suis énervé, ça fait trois fois que j'appelle pour mon remboursement optique.",
  "is_final": true
}
```

## Exemple de réponse Sofia

```json
{
  "sentiment": {
    "label": "negative",
    "urgency": "medium",
    "trend": "stable"
  },
  "advisor_cards": [
    {
      "type": "empathy",
      "title": "Désamorcer avant de répondre",
      "suggested_phrase": "Je comprends que la situation soit pénible..."
    },
    {
      "type": "compliance",
      "title": "Garde-fou métier",
      "message": "Ne confirme pas de montant, de droit ou de statut individuel sans vérification."
    }
  ],
  "can_autoreply": false,
  "handoff_required": true
}
```

## Règles de prod

- Ne jamais stocker de numéro de téléphone en clair dans Sofia.
- Ne jamais laisser Sofia confirmer un droit ou un montant individuel sans système source.
- Afficher les advisor cards en temps réel dans Akio/back-office.
- Logger les décisions, pas les données personnelles brutes.
- Évaluer les faux positifs/faux négatifs sentiment toutes les semaines en phase pilote.
- Prévoir un bouton conseiller : “Sofia se trompe” pour feedback immédiat.

## Connecteurs à brancher ensuite

- **Akio** : affichage conseiller + événements d'appel.
- **Azure Communication Services Call Automation** : entrée/sortie téléphonique + transcription.
- **Azure Voice Live / Foundry Speech** : agent vocal temps réel faible latence.
- **Azure AI Search** : sources contractuelles.
- **Arthus/Fabric** : vérification des dossiers, jamais en hallucination.
