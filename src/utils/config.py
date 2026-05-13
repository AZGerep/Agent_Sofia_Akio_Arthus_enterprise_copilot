"""Centralized runtime configuration for Agent Sofia.

The defaults are intentionally developer-friendly outside production and strict in
production. Do not bypass these checks in application code; use this module as the
single source of truth for environment, auth, storage and connector behavior.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _truthy(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _int_env(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _float_env(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a float") from exc


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    environment: str = field(default_factory=lambda: os.getenv("ENVIRONMENT", "development").lower())
    service_name: str = field(default_factory=lambda: os.getenv("SERVICE_NAME", "agent-sofia"))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))

    # Auth
    auth_mode: str = field(default_factory=lambda: os.getenv("AUTH_MODE", "disabled").lower())
    api_keys: tuple[str, ...] = field(default_factory=lambda: tuple(_csv(os.getenv("SOFIA_API_KEYS"))))
    entra_tenant_id: str | None = field(default_factory=lambda: os.getenv("ENTRA_TENANT_ID"))
    entra_audience: str | None = field(default_factory=lambda: os.getenv("ENTRA_AUDIENCE"))
    auth_issuer: str | None = field(default_factory=lambda: os.getenv("ENTRA_ISSUER"))
    allow_query_auth_token: bool = field(
        default_factory=lambda: _truthy(os.getenv("ALLOW_QUERY_AUTH_TOKEN"), default=False)
    )

    # Network / CORS / docs
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(_csv(os.getenv("CORS_ORIGINS", "https://gerep.fr,https://www.gerep.fr")))
    )
    expose_api_docs: bool = field(
        default_factory=lambda: _truthy(
            os.getenv("EXPOSE_API_DOCS"),
            default=os.getenv("ENVIRONMENT", "development").lower() != "production",
        )
    )

    # Rate limiting
    rate_limit_requests: int = field(default_factory=lambda: _int_env("RATE_LIMIT_REQUESTS", 100))
    rate_limit_window_seconds: int = field(default_factory=lambda: _int_env("RATE_LIMIT_WINDOW_SECONDS", 60))

    # Agent/model
    azure_openai_endpoint: str | None = field(default_factory=lambda: os.getenv("AZURE_OPENAI_ENDPOINT"))
    azure_openai_api_key: str | None = field(default_factory=lambda: os.getenv("AZURE_OPENAI_API_KEY"))
    azure_openai_api_version: str = field(
        default_factory=lambda: os.getenv("AZURE_OPENAI_API_VERSION", os.getenv("OPENAI_API_VERSION", "2024-02-15-preview"))
    )
    azure_openai_deployment: str = field(
        default_factory=lambda: os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini"))
    )
    azure_openai_premium_deployment: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_PREMIUM_DEPLOYMENT", "gpt-4o"))
    azure_embedding_deployment: str = field(default_factory=lambda: os.getenv("AZURE_EMBEDDING_DEPLOYMENT", "text-embedding-3-small"))

    # Connectors and fallbacks
    allow_mocks: bool = field(
        default_factory=lambda: _truthy(os.getenv("ALLOW_MOCKS"), default=os.getenv("ENVIRONMENT", "development").lower() != "production")
    )
    use_mock_connectors: bool = field(
        default_factory=lambda: _truthy(os.getenv("USE_MOCK_CONNECTORS"), default=os.getenv("ENVIRONMENT", "development").lower() != "production")
    )
    allow_dev_fallbacks: bool = field(
        default_factory=lambda: _truthy(os.getenv("ALLOW_DEV_FALLBACKS"), default=os.getenv("ENVIRONMENT", "development").lower() != "production")
    )
    require_key_vault: bool = field(
        default_factory=lambda: _truthy(os.getenv("REQUIRE_KEY_VAULT"), default=os.getenv("ENVIRONMENT", "development").lower() == "production")
    )

    # Storage
    data_dir: str = field(default_factory=lambda: os.getenv("SOFIA_DATA_DIR", "/tmp/agent-sofia"))
    user_hash_salt: str = field(default_factory=lambda: os.getenv("USER_HASH_SALT", "agent-sofia-dev-salt"))

    # RAG/cache
    max_query_length: int = field(default_factory=lambda: _int_env("MAX_QUERY_LENGTH", 4000))
    max_context_chars: int = field(default_factory=lambda: _int_env("MAX_CONTEXT_CHARS", 6000))
    semantic_cache_threshold: float = field(default_factory=lambda: _float_env("SEMANTIC_CACHE_THRESHOLD", 0.95))

    # Uploads / realtime
    max_upload_bytes: int = field(default_factory=lambda: _int_env("MAX_UPLOAD_BYTES", 10 * 1024 * 1024))
    max_ws_message_bytes: int = field(default_factory=lambda: _int_env("MAX_WS_MESSAGE_BYTES", 10 * 1024))
    voice_session_ttl_seconds: int = field(default_factory=lambda: _int_env("VOICE_SESSION_TTL_SECONDS", 3600))

    # Azure auth model
    use_managed_identity_for_azure_openai: bool = field(
        default_factory=lambda: _truthy(os.getenv("USE_MANAGED_IDENTITY_FOR_AZURE_OPENAI"), default=os.getenv("ENVIRONMENT", "development").lower() == "production")
    )

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def auth_required(self) -> bool:
        if self.is_production:
            return True
        return self.auth_mode in {"api_key", "entra_jwt"}

    @property
    def public_paths(self) -> tuple[str, ...]:
        paths = ["/health", "/health/liveness", "/health/readiness"]
        if self.expose_api_docs and not self.is_production:
            paths.extend(["/docs", "/openapi.json", "/redoc"])
        return tuple(paths)

    def validate_for_startup(self) -> list[str]:
        """Return configuration errors that must block startup in production."""
        errors: list[str] = []
        if self.rate_limit_requests <= 0:
            errors.append("RATE_LIMIT_REQUESTS must be > 0")
        if self.rate_limit_window_seconds <= 0:
            errors.append("RATE_LIMIT_WINDOW_SECONDS must be > 0")
        if self.max_query_length < 128:
            errors.append("MAX_QUERY_LENGTH is too low for a useful production service")
        if self.voice_session_ttl_seconds <= 0:
            errors.append("VOICE_SESSION_TTL_SECONDS must be > 0")
        if not 0.0 < self.semantic_cache_threshold <= 1.0:
            errors.append("SEMANTIC_CACHE_THRESHOLD must be in ]0,1]")

        if self.is_production:
            if self.auth_mode not in {"api_key", "entra_jwt"}:
                errors.append("AUTH_MODE must be api_key or entra_jwt in production")
            if self.auth_mode == "api_key":
                if not self.api_keys:
                    errors.append("SOFIA_API_KEYS must contain at least one key when AUTH_MODE=api_key")
                if any(len(key) < 32 for key in self.api_keys):
                    errors.append("SOFIA_API_KEYS entries must be at least 32 characters in production")
            if self.auth_mode == "entra_jwt" and (not self.entra_tenant_id or not self.entra_audience):
                errors.append("ENTRA_TENANT_ID and ENTRA_AUDIENCE are required when AUTH_MODE=entra_jwt")
            if self.allow_query_auth_token:
                errors.append("ALLOW_QUERY_AUTH_TOKEN must stay false in production")
            if self.use_mock_connectors or self.allow_mocks:
                errors.append("Mocks/fallback connectors are forbidden in production")
            if self.allow_dev_fallbacks:
                errors.append("ALLOW_DEV_FALLBACKS must be false in production")
            if not self.azure_openai_endpoint:
                errors.append("AZURE_OPENAI_ENDPOINT is required in production")
            if not self.use_managed_identity_for_azure_openai and not self.azure_openai_api_key:
                errors.append("AZURE_OPENAI_API_KEY is required only when USE_MANAGED_IDENTITY_FOR_AZURE_OPENAI=false")
            if not self.require_key_vault:
                errors.append("REQUIRE_KEY_VAULT must be true in production")
            if not os.getenv("KEY_VAULT_URL"):
                errors.append("KEY_VAULT_URL is required in production")
            if self.expose_api_docs:
                errors.append("EXPOSE_API_DOCS must be false in production")
            if not self.cors_origins or "*" in self.cors_origins:
                errors.append("CORS_ORIGINS must be explicit and must not contain '*' in production")
            if self.user_hash_salt == "agent-sofia-dev-salt" or len(self.user_hash_salt) < 32:
                errors.append("USER_HASH_SALT must be a unique high-entropy value in production")
            data_path = Path(self.data_dir)
            if str(data_path).startswith("/tmp"):
                errors.append("SOFIA_DATA_DIR must be durable storage in production, not /tmp")
        return errors


def assert_no_mock_in_production(use_mock: bool, connector_name: str) -> None:
    settings = get_settings()
    if settings.is_production and use_mock:
        raise RuntimeError(f"{connector_name}: mock mode is forbidden in production")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Clear cached settings for tests that mutate environment variables."""
    get_settings.cache_clear()


# Backward-compatible alias used by older modules/tests.
config = get_settings()
