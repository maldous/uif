"""Uncredentialed OpenRouter catalogue reads for the provider roster."""

from http.client import HTTPException, HTTPSConnection

from .handoff_store import Hold, decode
from .provider_catalogue import catalogue_diagnostic
from .provider_discovery import ProviderReadCooldown, metadata_retry_delay, read_provider_thread

_MAX_BODY = 2 * 1024 * 1024
_TIMEOUT_SECONDS = 5
_MAX_AGE_SECONDS = 60


def _read_catalogue():
    connection = HTTPSConnection("openrouter.ai", timeout=_TIMEOUT_SECONDS)
    try:
        connection.request("GET", "/api/v1/models", headers={"Accept": "application/json"})
        with connection.getresponse() as response:
            if response.status in (429, 503):
                delay = metadata_retry_delay(response.getheader("Retry-After"))
                if delay is not None:
                    raise ProviderReadCooldown(delay)
            if response.status != 200:
                raise Hold("openrouter_catalogue_unavailable")
            if response.getheader("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                raise Hold("openrouter_catalogue_response_media")
            return decode(response.read(_MAX_BODY + 1), limit=_MAX_BODY)
    except (OSError, HTTPException):
        raise Hold("openrouter_catalogue_unavailable") from None
    finally:
        connection.close()


def openrouter_catalogue_diagnostic():
    async def observe():
        return await read_provider_thread(_read_catalogue)

    return catalogue_diagnostic("candidate-openrouter", "openrouter-models", observe,
                                max_age_seconds=_MAX_AGE_SECONDS)
