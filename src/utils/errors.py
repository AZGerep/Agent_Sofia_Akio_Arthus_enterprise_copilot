"""Standardized error handling."""
from fastapi import HTTPException


class SofianError(Exception):
    """Base Sofian exception."""
    code = "UNKNOWN_ERROR"
    status_code = 500


class ValidationError(SofianError):
    """Validation failed."""
    code = "VALIDATION_FAILED"
    status_code = 422


class RateLimitError(SofianError):
    """Rate limit exceeded."""
    code = "RATE_LIMIT_EXCEEDED"
    status_code = 429


def handle_error(e: Exception) -> HTTPException:
    """Convert exception to HTTP response."""
    if isinstance(e, ValidationError):
        return HTTPException(status_code=422, detail=e.code)
    if isinstance(e, RateLimitError):
        return HTTPException(status_code=429, detail=e.code)
    if isinstance(e, SofianError):
        return HTTPException(status_code=e.status_code, detail=e.code)
    return HTTPException(status_code=500, detail="Internal error")