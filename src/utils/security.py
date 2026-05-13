"""Authentication, authorization and request security utilities."""
from __future__ import annotations

import hmac
import logging
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any, Iterable

from fastapi import Header, HTTPException, Request, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.utils.config import get_settings

logger = logging.getLogger(__name__)
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthContext:
    subject: str
    roles: tuple[str, ...] = ()
    tenant_id: str | None = None
    raw_claims: dict[str, Any] | None = None

    def has_role(self, allowed: Iterable[str]) -> bool:
        allowed_set = set(allowed)
        return bool(allowed_set.intersection(self.roles))


def _extract_bearer_token(authorization_header: str | None) -> str | None:
    if not authorization_header:
        return None
    scheme, _, value = authorization_header.partition(" ")
    if scheme.lower() != "bearer" or not value:
        return None
    return value.strip()


def validate_api_key(provided: str | None) -> AuthContext:
    settings = get_settings()
    if not provided or not any(hmac.compare_digest(provided, key) for key in settings.api_keys):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing API key")
    return AuthContext(subject="api-key-client", roles=("admin", "reviewer", "user", "ops"))


async def require_auth(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Security(_bearer),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> AuthContext:
    """Authenticate a request.

    Supported modes:
    - disabled: only allowed outside production
    - api_key: static shared API key(s), suitable behind APIM during pilots
    - entra_jwt: Microsoft Entra JWT validation via JWKS
    """
    settings = get_settings()

    if not settings.auth_required:
        return AuthContext(subject="anonymous-dev", roles=("admin", "reviewer", "user", "ops"))

    if settings.auth_mode == "api_key":
        provided = x_api_key
        if credentials and credentials.scheme.lower() == "bearer":
            provided = provided or credentials.credentials
        return validate_api_key(provided)

    if settings.auth_mode == "entra_jwt":
        if not credentials or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
        return _validate_entra_jwt(credentials.credentials)

    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Invalid auth configuration")


def authenticate_websocket_headers(headers: dict[str, str] | Any, query_params: dict[str, str] | Any) -> AuthContext:
    """Authenticate WebSocket handshakes without accepting secret-bearing query strings in production."""
    settings = get_settings()
    if not settings.auth_required:
        return AuthContext(subject="anonymous-dev", roles=("admin", "reviewer", "user", "ops"))

    def _get_header(name: str) -> str | None:
        try:
            return headers.get(name)
        except Exception:
            return None

    if settings.auth_mode == "api_key":
        provided = _get_header("X-API-Key") or _get_header("x-api-key")
        if not provided and settings.allow_query_auth_token and not settings.is_production:
            provided = query_params.get("api_key")
        return validate_api_key(provided)

    if settings.auth_mode == "entra_jwt":
        token = _extract_bearer_token(_get_header("Authorization") or _get_header("authorization"))
        if not token and settings.allow_query_auth_token and not settings.is_production:
            token = query_params.get("access_token")
        if not token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
        return _validate_entra_jwt(token)

    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Invalid auth configuration")


def _validate_entra_jwt(token: str) -> AuthContext:
    settings = get_settings()
    try:
        import jwt
        from jwt import PyJWKClient
    except Exception as exc:  # pragma: no cover - exercised when dependency missing
        logger.error("PyJWT is required for AUTH_MODE=entra_jwt: %s", exc)
        raise HTTPException(status_code=500, detail="JWT validation dependency missing") from exc

    tenant_id = settings.entra_tenant_id
    audience = settings.entra_audience
    issuer = settings.auth_issuer or f"https://login.microsoftonline.com/{tenant_id}/v2.0"
    jwks_uri = f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys"

    try:
        signing_key = PyJWKClient(jwks_uri).get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "iat", "aud", "iss"]},
        )
    except Exception as exc:
        logger.warning("JWT validation failed: %s", exc)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid bearer token") from exc

    roles = tuple(claims.get("roles") or claims.get("scp", "").split())
    subject = claims.get("oid") or claims.get("sub") or "unknown"
    tenant_claim = claims.get("tid")
    if settings.entra_tenant_id and tenant_claim and tenant_claim != settings.entra_tenant_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid bearer token")
    return AuthContext(subject=subject, roles=roles, tenant_id=tenant_claim, raw_claims=claims)


def require_roles(*allowed_roles: str):
    async def dependency(auth: AuthContext = Security(require_auth)) -> AuthContext:
        if not allowed_roles or auth.has_role(allowed_roles) or "admin" in auth.roles:
            return auth
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")

    return dependency


class InMemoryRateLimiter:
    """Small per-process sliding-window limiter.

    This is intentionally simple. In production behind multiple replicas, put APIM
    rate-limit policies or Redis-backed limiting in front of this service.
    """

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, int, int]:
        settings = get_settings()
        now = time.monotonic()
        window_start = now - settings.rate_limit_window_seconds
        queue = self._hits[key]
        while queue and queue[0] < window_start:
            queue.popleft()
        if len(queue) >= settings.rate_limit_requests:
            return False, 0, settings.rate_limit_requests
        queue.append(now)
        remaining = max(0, settings.rate_limit_requests - len(queue))
        return True, remaining, settings.rate_limit_requests


rate_limiter = InMemoryRateLimiter()
