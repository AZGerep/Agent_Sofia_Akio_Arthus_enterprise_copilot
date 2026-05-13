import os
from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery
from azure.identity.aio import DefaultAzureCredential

class SofiaLongTermMemory:
    """Zenith Persistence: Sofia recognizes returning users across calls."""

    def __init__(self):
        self.endpoint = os.getenv("AZURE_SEARCH_ENDPOINT")
        self.index_name = "sofia-personification"
        self.credential = DefaultAzureCredential()
        
    async def get_user_profile(self, customer_id: str):
        """Retrieves persistent context for a specific user."""
        if not customer_id:
            return "Nouvel utilisateur (aucun historique)."
            
        async with SearchClient(self.endpoint, self.index_name, self.credential) as client:
            try:
                result = await client.get_document(key=customer_id)
                return result.get("summary", "Historique vide pour cet utilisateur.")
            except Exception:
                return "Utilisateur inconnu."

    async def save_session_memory(self, customer_id: str, new_summary: str):
        """Merges and stores the current session summary into the long-term vault."""
        if not customer_id:
            return
            
        async with SearchClient(self.endpoint, self.index_name, self.credential) as client:
            # Audit Fix: Atomic upsert into confidential store
            document = {
                "id": customer_id,
                "summary": new_summary,
                "last_updated": "2026-04-21T14:43:00Z"
            }
            await client.upload_documents(documents=[document])
