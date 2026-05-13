"""Azure Key Vault secret access with strict production behavior."""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

try:
    from azure.core.exceptions import ClientAuthenticationError, ResourceNotFoundError
    from azure.identity import DefaultAzureCredential
    from azure.keyvault.secrets import SecretClient
except Exception:  # pragma: no cover - optional Azure SDK absent in local contract tests
    class ClientAuthenticationError(Exception):
        pass

    class ResourceNotFoundError(Exception):
        pass

    DefaultAzureCredential = None  # type: ignore[assignment]
    SecretClient = None  # type: ignore[assignment]

from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class AzureSecretManager:
    """Singleton manager for Azure Key Vault secrets.

    Production rule: when Key Vault is required, missing vault/client/secret is a
    hard failure. Returning env defaults silently in prod is how bad incidents are born.
    """

    _instance = None
    _cache: dict[str, str] = {}

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, vault_url: Optional[str] = None):
        if hasattr(self, "initialized"):
            return
        self.settings = get_settings()
        self.vault_url = vault_url or os.environ.get("KEY_VAULT_URL")
        self.client: SecretClient | None = None
        self.initialized = True
        if self.vault_url:
            if DefaultAzureCredential is None or SecretClient is None:
                logger.warning("Azure Key Vault SDK is not installed; Key Vault client disabled")
                if self.settings.require_key_vault:
                    raise RuntimeError("azure_key_vault_sdk_missing")
            else:
                try:
                    self.credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
                    self.client = SecretClient(vault_url=self.vault_url, credential=self.credential)
                    logger.info("AzureSecretManager initialized for configured Key Vault")
                except TypeError:  # older SDK compatibility
                    self.credential = DefaultAzureCredential()
                    self.client = SecretClient(vault_url=self.vault_url, credential=self.credential)
                except Exception as exc:
                    logger.warning("Failed to initialize Azure Secret Client: %s", exc)
                    if self.settings.require_key_vault:
                        raise RuntimeError("key_vault_client_initialization_failed") from exc
        elif self.settings.require_key_vault:
            raise RuntimeError("KEY_VAULT_URL is required when REQUIRE_KEY_VAULT=true")
        else:
            logger.info("AzureSecretManager: no Key Vault configured; using explicit defaults only")

    async def get_secret(self, secret_name: str, default_value: str | None = None) -> str | None:
        if secret_name in self._cache:
            return self._cache[secret_name]
        if not self.client:
            if self.settings.require_key_vault:
                raise RuntimeError("key_vault_client_unavailable")
            return default_value
        try:
            secret = await asyncio.to_thread(self.client.get_secret, secret_name)
            self._cache[secret_name] = secret.value
            return secret.value
        except ResourceNotFoundError as exc:
            logger.error("Required secret not found in Key Vault: %s", secret_name)
            if self.settings.require_key_vault:
                raise RuntimeError("required_secret_missing") from exc
            return default_value
        except ClientAuthenticationError as exc:
            logger.error("Azure Key Vault authentication failed")
            if self.settings.require_key_vault:
                raise RuntimeError("key_vault_authentication_failed") from exc
            return default_value
        except Exception as exc:
            logger.error("Error accessing Key Vault: %s", exc)
            if self.settings.require_key_vault:
                raise RuntimeError("key_vault_access_failed") from exc
            return default_value

    def clear_cache(self) -> None:
        self._cache.clear()


secret_manager = AzureSecretManager()
