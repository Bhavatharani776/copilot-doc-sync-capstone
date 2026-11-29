"""Data models for the sample API."""


class HealthResponse:
    """Describe the response returned by the health endpoint."""

    status: str
    message: str


def get_health_status() -> HealthResponse:
    """Return the current service health information."""
    return HealthResponse()
