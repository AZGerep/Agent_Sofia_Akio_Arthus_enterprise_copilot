from __future__ import annotations

import logging
import os
from typing import Any

import httpx

try:
    from azure.identity import DefaultAzureCredential  # type: ignore
except Exception:  # pragma: no cover - Azure SDK optional in local tests
    DefaultAzureCredential = None  # type: ignore

from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class SofiaSafetyAuditor:
    """Azure AI Content Safety jailbreak detector with strict production behavior."""

    def __init__(self):
        self.endpoint = os.getenv("AZURE_CONTENT_SAFETY_ENDPOINT")
        self.settings = get_settings()
        self.credential: Any = None
        if DefaultAzureCredential is not None:
            try:
                self.credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
            except TypeError:  # compatibility with older SDKs/mocks
                self.credential = DefaultAzureCredential()

    async def check_jailbreak(self, text: str) -> bool:
        if not self.endpoint:
            if self.settings.is_production:
                raise RuntimeError("AZURE_CONTENT_SAFETY_ENDPOINT is required in production")
            return True
        if self.credential is None:
            if self.settings.is_production:
                raise RuntimeError("azure-identity is required for Content Safety in production")
            return True

        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"{self.endpoint.rstrip('/')}/contentsafety/text:shield?api-version=2024-02-15-preview",
                headers={"Authorization": f"Bearer {await self.get_token()}", "Content-Type": "application/json"},
                json={"userPrompt": text},
            )
            response.raise_for_status()
            data = response.json()
            return not data.get("jailbreakDetection", {}).get("detected", False)

    async def get_token(self) -> str:
        if self.credential is None:
            raise RuntimeError("Azure credential is unavailable")
        token = self.credential.get_token("https://cognitiveservices.azure.com/.default")
        return token.token


def get_safety_auditor() -> SofiaSafetyAuditor:
    if not hasattr(get_safety_auditor, "_instance"):
        get_safety_auditor._instance = SofiaSafetyAuditor()
    return get_safety_auditor._instance
