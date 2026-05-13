"""Azure OpenAI runtime factory supporting API keys and Managed Identity."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from src.utils.config import get_settings
from src.utils.langchain_compat import AzureChatOpenAI, AzureOpenAIEmbeddings


@dataclass(frozen=True)
class AzureOpenAIAuthPlan:
    mode: str
    endpoint: str | None
    deployment: str | None
    api_version: str
    ready: bool
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "endpoint": self.endpoint,
            "deployment": self.deployment,
            "api_version": self.api_version,
            "ready": self.ready,
            "reason": self.reason,
        }


def _token_provider() -> Callable[[], str]:
    try:
        from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    except Exception as exc:  # pragma: no cover - depends on prod image optional deps
        raise RuntimeError("azure_identity_required_for_managed_identity") from exc
    credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
    return get_bearer_token_provider(credential, "https://cognitiveservices.azure.com/.default")


def azure_openai_auth_plan(*, deployment: str | None = None, embedding: bool = False) -> AzureOpenAIAuthPlan:
    settings = get_settings()
    chosen_deployment = deployment or (settings.azure_embedding_deployment if embedding else settings.azure_openai_deployment)
    if not settings.azure_openai_endpoint:
        return AzureOpenAIAuthPlan("not_configured", None, chosen_deployment, settings.azure_openai_api_version, False, "AZURE_OPENAI_ENDPOINT missing")
    if settings.use_managed_identity_for_azure_openai:
        return AzureOpenAIAuthPlan("managed_identity", settings.azure_openai_endpoint, chosen_deployment, settings.azure_openai_api_version, True)
    if settings.azure_openai_api_key:
        return AzureOpenAIAuthPlan("api_key", settings.azure_openai_endpoint, chosen_deployment, settings.azure_openai_api_version, True)
    return AzureOpenAIAuthPlan("not_configured", settings.azure_openai_endpoint, chosen_deployment, settings.azure_openai_api_version, False, "API key missing and managed identity disabled")


def _auth_kwargs() -> dict[str, Any]:
    settings = get_settings()
    if settings.use_managed_identity_for_azure_openai:
        return {"azure_ad_token_provider": _token_provider()}
    return {"api_key": settings.azure_openai_api_key}


def create_chat_model(*, deployment: str | None = None, temperature: float = 0.0, **kwargs: Any) -> Any:
    settings = get_settings()
    plan = azure_openai_auth_plan(deployment=deployment)
    if not plan.ready:
        raise RuntimeError(plan.reason or "azure_openai_not_configured")
    return AzureChatOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        azure_deployment=deployment or settings.azure_openai_deployment,
        openai_api_version=settings.azure_openai_api_version,
        temperature=temperature,
        **_auth_kwargs(),
        **kwargs,
    )


def create_embedding_model(*, deployment: str | None = None, **kwargs: Any) -> Any:
    settings = get_settings()
    plan = azure_openai_auth_plan(deployment=deployment, embedding=True)
    if not plan.ready:
        raise RuntimeError(plan.reason or "azure_embeddings_not_configured")
    return AzureOpenAIEmbeddings(
        azure_endpoint=settings.azure_openai_endpoint,
        azure_deployment=deployment or settings.azure_embedding_deployment,
        openai_api_version=settings.azure_openai_api_version,
        **_auth_kwargs(),
        **kwargs,
    )


def create_openai_health_probe() -> dict[str, Any]:
    return azure_openai_auth_plan().to_dict()
