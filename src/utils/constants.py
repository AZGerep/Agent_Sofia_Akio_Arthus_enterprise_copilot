"""Constants for Agent_Sofia."""


class ExpertRoutes:
    """Expert routing constants."""
    HEALTH = "health"
    RETIREMENT = "retirement"
    GENERAL = "general"

    DNIS_MAP = {
        "HEALTH": "health",
        "1": "health",
        "RETIRE": "retirement",
        "2": "retirement"
    }

    IVR_MAP = {
        "1": "health",
        "2": "retirement"
    }


class HealthStatus:
    """Health check statuses."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"


class Errors:
    """Error codes."""
    VALIDATION_FAILED = "VALIDATION_FAILED"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    UNKNOWN_ERROR = "UNKNOWN_ERROR"