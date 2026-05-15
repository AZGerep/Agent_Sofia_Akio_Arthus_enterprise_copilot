import pytest
import httpx
from unittest.mock import MagicMock, AsyncMock
from src.mcp_connectors.fabric import FabricConnector

@pytest.mark.asyncio
async def test_fabric_connector_initialization():
    config = {
        "workspace_id": "test_workspace",
        "lakehouse_id": "test_lakehouse",
        "use_mock": True
    }

    # We need to mock httpx.AsyncClient because it's called in __init__
    with MagicMock() as mock_httpx:
        # Mocking the module is tricky, let's just check the initialized client
        connector = FabricConnector(config)

        assert isinstance(connector._client, httpx.AsyncClient)
        assert connector._client.limits.max_connections == 20
        assert connector._client.limits.max_keepalive_connections == 10
        assert not connector._client.is_closed

        # Prepare for close check
        client = connector._client
        await connector.close()
        assert client.is_closed
