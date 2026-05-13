import logging
import os
import struct
from typing import Any

import httpx
import pyodbc
from azure.core.exceptions import ClientAuthenticationError
from azure.identity import DefaultAzureCredential

logger = logging.getLogger(__name__)


class FabricClientError(RuntimeError):
    """Sanitized Fabric client error safe to bubble to API/tool callers."""


class FabricClient:
    """Async client for Microsoft Fabric REST APIs with sanitized failures."""

    BASE_URL = "https://api.fabric.microsoft.com/v1"
    SCOPE = "https://analysis.windows.net/powerbi/api/.default"

    def __init__(self):
        self.credential = DefaultAzureCredential()
        self.client = httpx.AsyncClient(timeout=30.0)

    async def _get_auth_headers(self) -> dict[str, str]:
        """Retrieve and inject a Bearer token for Entra ID authentication."""
        try:
            token = self.credential.get_token(self.SCOPE)
            return {
                "Authorization": f"Bearer {token.token}",
                "Content-Type": "application/json",
            }
        except ClientAuthenticationError as exc:
            logger.exception("Fabric authentication failed", exc_info=exc)
            raise FabricClientError("fabric_authentication_failed") from exc

    async def _request_json(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        headers = await self._get_auth_headers()
        try:
            response = await self.client.request(method, url, headers=headers, **kwargs)
            response.raise_for_status()
            return response.json() if response.content else {}
        except httpx.HTTPStatusError as exc:
            logger.exception(
                "Fabric REST call failed status=%s method=%s url=%s",
                exc.response.status_code,
                method,
                url.split("?")[0],
            )
            raise FabricClientError("fabric_rest_call_failed") from exc
        except httpx.HTTPError as exc:
            logger.exception("Fabric REST transport failed method=%s url=%s", method, url.split("?")[0])
            raise FabricClientError("fabric_transport_failed") from exc

    async def list_workspaces(self) -> list[dict[str, Any]]:
        """Retrieve all workspaces accessible by the Service Principal / Managed Identity."""
        data = await self._request_json("GET", f"{self.BASE_URL}/workspaces")
        return data.get("value", [])

    async def list_semantic_models(self, workspace_id: str) -> list[dict[str, Any]]:
        """Retrieve semantic models within a Fabric workspace."""
        url = f"{self.BASE_URL}/workspaces/{workspace_id}/semanticModels"
        data = await self._request_json("GET", url)
        return data.get("value", [])

    async def execute_dax_query(self, dataset_id: str, dax_query: str) -> dict[str, Any]:
        """Execute a DAX query against a specified semantic model."""
        url = f"{self.BASE_URL}/datasets/{dataset_id}/executeQueries"
        payload = {
            "queries": [{"query": dax_query}],
            "serializerSettings": {"includeNulls": True},
        }
        return await self._request_json("POST", url, json=payload)

    async def execute_notebook(self, workspace_id: str, notebook_id: str, parameters: dict | None = None) -> dict[str, str]:
        """Trigger a Spark Notebook job within Microsoft Fabric."""
        headers = await self._get_auth_headers()
        url = f"{self.BASE_URL}/workspaces/{workspace_id}/items/{notebook_id}/jobs/instances"
        payload = {"executionData": {"parameters": parameters or {}}}
        try:
            response = await self.client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            return {"job_instance_id": response.headers.get("Location", "job_started")}
        except httpx.HTTPStatusError as exc:
            logger.exception("Fabric notebook start failed status=%s", exc.response.status_code)
            raise FabricClientError("fabric_notebook_start_failed") from exc
        except httpx.HTTPError as exc:
            logger.exception("Fabric notebook transport failed")
            raise FabricClientError("fabric_transport_failed") from exc

    async def query_lakehouse_sql(self, workspace_id: str, lakehouse_id: str, sql_query: str) -> list[dict[str, Any]]:
        """Execute a SQL query against a configured Fabric SQL endpoint."""
        logger.info("Targeting Fabric SQL endpoint lakehouse_id=%s", lakehouse_id)
        sql_endpoint = os.getenv("FABRIC_SQL_ENDPOINT")
        database_name = os.getenv("FABRIC_LAKEHOUSE_DB")
        if not sql_endpoint or not database_name:
            raise FabricClientError("fabric_sql_endpoint_not_configured")

        conn_str = (
            "Driver={ODBC Driver 18 for SQL Server};"
            f"Server={sql_endpoint},1433;"
            f"Database={database_name};"
            "Encrypt=yes;TrustServerCertificate=no;"
        )

        conn = None
        cursor = None
        try:
            token = self.credential.get_token("https://database.windows.net/.default").token
            token_bytes = token.encode("UTF-16-LE")
            token_struct = struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)
            sql_copt_ss_access_token = 1256

            conn = pyodbc.connect(conn_str, attrs_before={sql_copt_ss_access_token: token_struct})
            cursor = conn.cursor()
            cursor.execute(sql_query)

            columns = [column[0] for column in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except Exception as exc:
            logger.exception("Fabric SQL execution failed lakehouse_id=%s", lakehouse_id)
            raise FabricClientError("fabric_sql_execution_failed") from exc
        finally:
            if cursor is not None:
                cursor.close()
            if conn is not None:
                conn.close()

    async def close(self):
        """Cleanup HTTP client."""
        await self.client.aclose()
