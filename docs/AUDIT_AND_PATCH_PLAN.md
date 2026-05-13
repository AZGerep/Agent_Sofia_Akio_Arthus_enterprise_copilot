# Audit Technique et Plan d'Action "Bug Hunter Mode"

Ce rapport détaille les failles fonctionnelles, techniques et métier détectées dans la codebase de l'Agent Sofia, ainsi que le plan d'action pour les corriger.

## 1. Failles et Dette Technique Détectées

### 1.1 Architecture & Connecteurs (MCP)
- **BaseMCPConnector (Tenacity) :** La gestion des retries avec `Tenacity` dans `src/mcp_connectors/base.py` ne gère pas spécifiquement les exceptions de type transient (ex: `httpx.TimeoutException`). Un retry aveugle sur `Exception` peut provoquer des retries sur des erreurs métiers (ex: `404 Not Found` ou `403 Forbidden`).
- **FabricConnector :** Ce connecteur est incomplet (raise `NotImplementedError` dans `read` et `write` hors du mode mock). S'il doit être "production ready", l'implémentation doit au moins encapsuler correctement l'appel API HTTP vers OneLake/Fabric.
- **AkioConnector & ArthusConnector :** Le pooling des connexions HTTP/DB n'est pas optimisé pour un usage intensif, ni proprement libéré lors du cycle de vie de l'application (le `aclose()` ou `close()` n'est appelé que si le Garbage Collector s'en mêle, ou manuellement, ce qui n'est pas branché au `shutdown` de FastAPI dans `main.py`).

### 1.2 Conversation Store & Mémoire
- **HA Store Implémenté mais à lier :** Le `conversation_store.py` utilise maintenant Redis. Mais le nettoyage automatique des sessions et l'utilisation asynchrone nécessitent de s'assurer que FastAPI ferme ces pools proprement.
- **Voice Assist Sessions :** Dans `src/api/voice_assist.py`, l'état (`_sessions = {}`) est stocké en RAM (dictionnaire python global). C'est une faille critique en environnement multi-instance (Azure App Service scale-out). Les sessions vocales doivent être déplacées vers Redis via le `conversation_store.py` refactoré.

### 1.3 VoIP et Voice Streaming Bidirectionnel
- **Manque de WebSockets natifs :** `voice_assist.py` possède un endpoint `/ws/voice-assist` qui attend du JSON, pas de l'audio. Pour répondre au besoin "serveur vocal", nous devons implémenter l'ingestion de flux audio en temps réel, l'interfacer avec OpenAI (STT/TTS) pour le "Autonomous Voice Agent".
- **Intégration Téléphonique :** Le fichier `src/connectors/telephony.py` possède un `SofiaAkioConnector` qui pointe sur Azure Communication Services. C'est un mock intelligent mais l'intégration de la boucle complète n'est pas finie.

### 1.4 API Lifespan & Clean Shutdown
- L'événement de démarrage (`startup`) est présent dans `main.py` (via la vieille méthode `@app.on_event`), mais il manque un événement de `shutdown` pour fermer les connexions Redis, les clients HTTP (httpx) des connecteurs MCP, et la base de données.

## 2. Plan de Patch Efficace (Le "Fix")

1. **Migration Lifespan de FastAPI :**
   - Refactoriser `main.py` pour utiliser les `lifespan(app)` context managers (bonne pratique FastAPI).
   - Injecter la logique de fermeture propre pour Redis et les pools httpx (Akio, Arthus, etc).

2. **Refonte de Voice Assist vers Redis :**
   - Remplacer le dictionnaire en mémoire `_sessions` de `voice_assist.py` par l'utilisation de `conversation_store`. Cela rendra le voice assist "stateless" et "scale-ready".

3. **Optimisation des MCP Connectors :**
   - Préciser les retries dans `BaseMCPConnector` pour éviter les boucles d'erreurs (404, 401).
   - Lier la fermeture des clients HTTP (httpx) au `lifespan` de FastAPI.

4. **Serveur Vocal Interactif (Streaming Audio) :**
   - Étendre `src/connectors/telephony.py` pour fournir un vrai gestionnaire WebSocket qui gère le streaming Audio (PCM) bidirectionnel.
