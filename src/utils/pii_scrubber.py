from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger(__name__)

class SensitivePattern:
    """Regex wrapper kept len()-compatible for legacy tests/config validation."""

    def __init__(self, pattern: str, flags: int = 0):
        self.pattern = pattern
        self.regex = re.compile(pattern, flags)

    def search(self, text: str):
        return self.regex.search(text)

    def sub(self, repl, text: str):
        return self.regex.sub(repl, text)

    def __len__(self) -> int:
        return len(self.pattern)

    def __getattr__(self, item):
        return getattr(self.regex, item)


PII_PATTERNS = {
    # Flexible enough for French NIR with/without spaces and optional 2-3 digit key.
    "nir": SensitivePattern(r"\b[012]\s?\d{2}\s?\d{2}\s?\d{2}\s?\d{3}\s?\d{3}(?:\s?\d{2,3})?\b"),
    "ssn": SensitivePattern(r"\b\d{3}-\d{2}-\d{4}\b"),
    "phone": SensitivePattern(r"\b(?:\+33|0)[1-9](?:[\s.-]?\d{2}){4}\b"),
    "iban": SensitivePattern(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
    "email": SensitivePattern(r"\b[\w.+-]+@[\w.-]+\.\w+\b"),
    "credit_card": SensitivePattern(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
}

NIR_PATTERN = PII_PATTERNS["nir"]

try:  # Optional in local tests/builds.
    from azure.ai.textanalytics.aio import TextAnalyticsClient  # type: ignore
    from azure.core.credentials import AzureKeyCredential  # type: ignore
except Exception:  # pragma: no cover
    TextAnalyticsClient = None  # type: ignore
    AzureKeyCredential = None  # type: ignore


class SofiaPiiScrubber:
    """PII scrubber with regex-first fail-safe behavior."""

    def __init__(self):
        self.endpoint = os.getenv("AZURE_LANGUAGE_ENDPOINT")
        self.key = os.getenv("AZURE_LANGUAGE_KEY")
        self.client = None
        if self.endpoint and self.key and TextAnalyticsClient and AzureKeyCredential:
            self.client = TextAnalyticsClient(endpoint=self.endpoint, credential=AzureKeyCredential(self.key))

    async def scrub_text(self, text: str) -> str:
        if not text:
            return ""
        scrubbed = self._scrub_all_pii(text)
        if not self.client:
            return scrubbed
        try:
            async with self.client:
                response = await self.client.recognize_pii_entities([scrubbed])
                for doc in response:
                    if not getattr(doc, "is_error", False):
                        return doc.redacted_text
                    logger.warning("PII Scrubbing Azure error: %s", getattr(getattr(doc, "error", None), "message", "unknown"))
        except Exception as exc:
            logger.warning("PII Scrubbing Azure call failed; regex scrubbed text returned: %s", exc)
        return scrubbed

    def _scrub_all_pii(self, text: str) -> str:
        def redacter_nir(match):
            nir = match.group(0).replace(" ", "")
            return f"[NIR-REDACTED-{nir[:3]}***]"

        result = PII_PATTERNS["nir"].sub(redacter_nir, text)
        result = PII_PATTERNS["ssn"].sub("[SSN-REDACTED]", result)
        result = PII_PATTERNS["phone"].sub("[PHONE-REDACTED]", result)
        result = PII_PATTERNS["iban"].sub("[IBAN-REDACTED]", result)
        result = PII_PATTERNS["email"].sub("[EMAIL-REDACTED]", result)
        result = PII_PATTERNS["credit_card"].sub("[CARD-REDACTED]", result)
        return result

    def _scrub_nir(self, text: str) -> str:
        return self._scrub_all_pii(text)

    async def scrub_history(self, history: list[str]) -> list[str]:
        return [await self.scrub_text(item) for item in history]
