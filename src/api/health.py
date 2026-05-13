from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

from fastapi import APIRouter, Response, Security, status
from fastapi.responses import JSONResponse

# Connector and Key Vault imports are intentionally lazy so the core can be tested
# without Azure SDK packages before real integrations are in scope.
from src.utils.config import get_settings
from src.infrastructure.azure_openai_factory import create_openai_health_probe
from src.utils.security import AuthContext, require_roles

router = APIRouter(prefix="/health", tags=["SRE"])
logger = logging.getLogger(__name__)


def _done(start: float, status_value: str, message: str | None = None) -> dict[str, Any]:
    payload = {"status": status_value, "latency_ms": round((time.perf_counter() - start) * 1000, 2)}
    if message:
        payload["message"] = message[:200]
    return payload


async def check_key_vault() -> dict[str, Any]:
    start = time.perf_counter()
    settings = get_settings()
    try:
        if not os.getenv("KEY_VAULT_URL"):
            return _done(start, "error" if settings.require_key_vault else "skipped", "KEY_VAULT_URL not configured")
        from src.utils.azure_secrets import secret_manager
        value = await secret_manager.get_secret("Sofia-Health-Probe", default_value="configured")
        return _done(start, "ok" if value is not None else "error")
    except Exception as exc:
        logger.warning("Key Vault health check failed: %s", exc)
        return _done(start, "error", "key_vault_unavailable")


async def check_azure_openai() -> dict[str, Any]:
    start = time.perf_counter()
    settings = get_settings()
    probe = create_openai_health_probe()
    if not probe.get("ready"):
        return _done(start, "error" if settings.is_production else "skipped", str(probe.get("reason") or "azure_openai_not_configured"))
    return {**_done(start, "ok"), "auth_mode": probe.get("mode"), "deployment": probe.get("deployment")}


async def _connector_health(name: str, connector_cls, config: dict[str, Any] | None = None) -> dict[str, Any]:
    start = time.perf_counter()
    connector = None
    try:
        connector = connector_cls(config or {})
        healthy = await connector.health_check()
        return _done(start, "ok" if healthy else "error", None if healthy else f"{name} unhealthy")
    except Exception as exc:
        logger.warning("Connector %s health check failed: %s", name, exc)
        return _done(start, "error", f"{name}_unavailable")
    finally:
        if connector:
            try:
                await connector.close()
            except Exception:
                logger.debug("Failed closing connector %s", name, exc_info=True)


async def check_database() -> dict[str, Any]:
    try:
        from src.mcp_connectors.arthus import ArthusConnector
    except Exception:
        return {"status": "skipped", "latency_ms": 0, "message": "arthus_connector_dependencies_missing"}
    return await _connector_health("arthus", ArthusConnector)


async def check_fabric() -> dict[str, Any]:
    try:
        from src.mcp_connectors.fabric import FabricConnector
    except Exception:
        return {"status": "skipped", "latency_ms": 0, "message": "fabric_connector_dependencies_missing"}
    return await _connector_health("fabric", FabricConnector, {"workspace_id": os.getenv("FABRIC_WORKSPACE_ID"), "lakehouse_id": os.getenv("FABRIC_LAKEHOUSE_ID")})


async def check_akio() -> dict[str, Any]:
    try:
        from src.mcp_connectors.akio import AkioConnector
    except Exception:
        return {"status": "skipped", "latency_ms": 0, "message": "akio_connector_dependencies_missing"}
    return await _connector_health("akio", AkioConnector, {"base_url": os.getenv("AKIO_BASE_URL", "https://api.akio.com/v1")})


async def check_arthus() -> dict[str, Any]:
    return await check_database()


async def check_mcp_server() -> dict[str, Any]:
    start = time.perf_counter()
    url = os.getenv("FABRIC_MCP_HEALTH_URL")
    if not url:
        return _done(start, "skipped", "FABRIC_MCP_HEALTH_URL not configured")
    try:
        import httpx

        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(url)
        return _done(start, "ok" if response.status_code == 200 else "error", f"status {response.status_code}")
    except Exception as exc:
        logger.warning("MCP health check failed: %s", exc)
        return _done(start, "error", "mcp_unavailable")


@router.get("/liveness")
async def liveness():
    return {"status": "alive"}


def _prod_readiness_blockers() -> list[str]:
    blockers: list[str] = []
    if os.getenv("SOFIA_REAL_AKIO_CONNECTOR_READY", "false").lower() not in {"1", "true", "yes", "on"}:
        blockers.append("real_akio_connector_missing_or_not_validated")
    if os.getenv("SOFIA_REAL_ARTHUS_CONNECTOR_READY", "false").lower() not in {"1", "true", "yes", "on"}:
        blockers.append("real_arthus_connector_missing_or_not_validated")
    if os.getenv("SOFIA_DURABLE_AUDIT_STORE_READY", "false").lower() not in {"1", "true", "yes", "on"}:
        blockers.append("durable_immutable_audit_store_missing")
    if os.getenv("SOFIA_DPO_VALIDATION_COMPLETE", "false").lower() not in {"1", "true", "yes", "on"}:
        blockers.append("dpo_security_business_validation_missing")
    return blockers


@router.get("/readiness")
async def readiness():
    settings = get_settings()
    errors = settings.validate_for_startup()
    prod_blockers = _prod_readiness_blockers()
    payload = {
        "status": "not_prod_ready" if prod_blockers else "ready",
        "stage": "staging_core_only" if prod_blockers else "production_ready",
        "core_ready": not errors,
        "connectors_ready": not any("connector" in item for item in prod_blockers),
        "audit_ready": "durable_immutable_audit_store_missing" not in prod_blockers,
        "identity_scope_ready": True,
        "prod_blockers": prod_blockers,
        "config_errors": errors,
        "truth_boundary": "Akio and Arthus real connectors are outside current core scope; readiness stays honest until they are validated.",
    }
    if settings.is_production and (errors or prod_blockers):
        return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload)
    return payload


@router.get("/deep")
async def deep_health(auth: AuthContext = Security(require_roles("admin", "ops"))):
    overall_start = time.perf_counter()

    async def with_timeout(coro, timeout=5.0):
        try:
            return await asyncio.wait_for(coro, timeout=timeout)
        except asyncio.TimeoutError:
            return {"status": "error", "latency_ms": timeout * 1000, "message": "timeout"}
        except Exception as exc:
            logger.warning("Deep health subcheck failed: %s", exc)
            return {"status": "error", "latency_ms": 0, "message": "dependency_check_failed"}

    names = ["key_vault", "azure_openai", "fabric", "akio", "arthus", "mcp_server"]
    checks = [check_key_vault(), check_azure_openai(), check_fabric(), check_akio(), check_arthus(), check_mcp_server()]
    results = await asyncio.gather(*(with_timeout(c) for c in checks))
    dependencies = dict(zip(names, results))

    critical = {"azure_openai", "arthus"} if get_settings().is_production else set()
    has_critical_failure = any(name in critical and value.get("status") == "error" for name, value in dependencies.items())
    has_error = any(value.get("status") == "error" for value in dependencies.values())
    health_status = "unhealthy" if has_critical_failure else "degraded" if has_error else "healthy"
    body = {
        "status": health_status,
        "dependencies": dependencies,
        "response_time_ms": round((time.perf_counter() - overall_start) * 1000, 2),
    }
    if health_status == "unhealthy":
        return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=body)
    return body
