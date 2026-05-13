"""Prometheus metrics endpoint."""
from __future__ import annotations

from fastapi import APIRouter, Response, Security
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.utils.security import AuthContext, require_roles

router = APIRouter(tags=["monitoring"])


@router.get("/metrics")
async def metrics_endpoint(auth: AuthContext = Security(require_roles("admin", "ops"))):
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
