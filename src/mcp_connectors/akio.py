import httpx
import logging
import asyncio
from typing import Dict, Any, Optional
from .base import BaseMCPConnector

logger = logging.getLogger(__name__)

class AkioConnector(BaseMCPConnector):
    """
    MCP Connector for the Akio Hub (Omnichannel communication).
    'Diamond Grade' Update: Async native implementation using httpx.
    """

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.api_key = config.get("api_key")
        self.base_url = config.get("base_url", "https://api.akio.com/v1")
        self.use_mock = config.get("use_mock", self.settings.use_mock_connectors)
        self.assert_mock_allowed(self.use_mock)
        self._client = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            # Diamond Grade: Secure API Key retrieval
            api_key = await self.secret_manager.get_secret("AKIO-API-KEY", self.api_key)
            
            # Consultant Fix: Connection pooling with limits
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={"Authorization": f"Bearer {api_key}"},
                limits=httpx.Limits(
                    max_connections=20,
                    max_keepalive_connections=10
                ),
                timeout=30.0
            )
        return self._client

    async def read(self, query: Dict[str, Any]) -> Dict[str, Any]:
        """Retrieves incoming communications from Akio (Async) with Resilience."""
        read_type = query.get("type")
        msg_id = query.get("id")

        if self.use_mock:
            await asyncio.sleep(0.05)
            return self._get_mock_data(read_type, msg_id)

        async def _execute_read():
            client = await self._get_client()
            response = await client.get(f"/{read_type}/{msg_id}")
            response.raise_for_status()
            return response.json()

        return await self.resilient_call(_execute_read)

    async def write(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Performs actions in Akio (Async) with Resilience."""
        write_type = data.get("type")
        
        if self.use_mock:
            await asyncio.sleep(0.05)
            self.logger.info("[MOCK] Performing Akio action write_type=%s", write_type)
            return {"status": "success", "akio_id": "AKIO_ACT_998877"}

        async def _execute_write():
            client = await self._get_client()
            response = await client.post(f"/{write_type}", json=data.get("payload"))
            response.raise_for_status()
            return response.json()

        return await self.resilient_call(_execute_write)

    async def health_check(self) -> bool:
        if self.use_mock:
            return True
        client = await self._get_client()
        try:
            response = await client.get("/health")
            return response.status_code == 200
        except Exception:
            self.logger.debug("Akio health check failed", exc_info=True)
            return False

    def _get_mock_data(self, read_type: str, identifier: str) -> Dict[str, Any]:
        """Dummy communication data."""
        if read_type == "message":
            return {
                "id": identifier or "MSG-123",
                "channel": "Email",
                "sender": "client@example.com",
                "subject": "Demande de remboursement optique",
                "body": "Bonjour, je voudrais savoir quel est mon reste à charge pour un devis optique de 450€.",
                "timestamp": "2026-04-21T10:00:00Z"
            }
        return {"status": "not_found", "message": f"Type {read_type} not found in Akio mock"}

    async def close(self):
        if self._client:
            await self._client.aclose()
        await super().close()
