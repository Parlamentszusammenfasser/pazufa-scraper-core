"""Helpers of the `Uploader` that don't depend on its state."""

from __future__ import annotations

import gzip
import ipaddress
import logging
import random
from collections import Counter
from collections.abc import Generator
from typing import Any
from uuid import UUID

import httpx
from pydantic import AnyHttpUrl, SecretStr, ValidationError

from ..api_convert import (
    _CLIENT_SITZUNG_CLASSES,
    _CLIENT_VORGANG_CLASSES,
    ClientSitzung,
    ClientVorgang,
    from_client_model,
    to_api_model,
)
from ..api_model import Sitzung, Vorgang
from ..api_model_working import WorkingSitzung, WorkingVorgang

try:
    from compression import zstd  # ty: ignore[import-not-found]
except ImportError:  # Python before 3.14, or built without zstd
    zstd = None

LOGGER = logging.getLogger(__name__)

_MAX_RETRY_DELAY = 60
_MIN_RATE_LIMIT_PAUSE = 1.0


def _to_secret(api_key: str | SecretStr) -> SecretStr:
    """If the api_key is not a SecretStr already it is wrapped as such.

    This is **no** encryption. But in logs the string is displayed as ****.

    Only an empty or missing key is rejected here. A wrong one is discovered by
    `Uploader.open`, and testing more would lead to unwrapping the SecretStr, if
    the API key is provided as such.

    Whitespace around a plain string is removed: httpx rejects a key with a line
    break at the end, with an error message that contains the key.
    """
    if isinstance(api_key, str):
        api_key = SecretStr(api_key.strip())
    if not api_key:  # also None, which a missing Scrapy setting returns
        raise ValueError("api_key is empty")
    return api_key


def _to_uuid(scraper_id: str | UUID) -> UUID:
    """Parse the scraper id, which settings and environment variables hold as text."""
    if isinstance(scraper_id, UUID):
        return scraper_id
    try:
        # str() also covers None, which a missing Scrapy setting returns.
        return UUID(str(scraper_id).strip())
    except ValueError:
        raise ValueError(f"scraper_id is not a valid UUID: {scraper_id!r}") from None


def _to_url(api_url: str | AnyHttpUrl) -> AnyHttpUrl:
    """Parse the URL, without repeating a possible password in the error."""
    try:
        return AnyHttpUrl(api_url)
    except ValidationError as exc:
        reason = exc.errors(include_input=False)[0]["msg"]
        raise ValueError(f"api_url is invalid: {reason}") from None


def _is_local(host: str) -> bool:
    """Return whether a host name or IP address is the local machine."""
    host = host.strip("[]")  # AnyHttpUrl keeps the brackets of IPv6 addresses
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:  # a host name, not an IP address
        return False


def _check_url(url: AnyHttpUrl, *, allow_unsafe_http: bool) -> None:
    """Raise if the URL has credentials or can't receive the API key safely."""
    if url.username or url.password:
        # The message leaves out the URL, so the password doesn't end up in logs.
        raise ValueError("api_url must not contain a username or password")
    host = url.host or ""
    if url.scheme == "https" or _is_local(host):
        return
    if not allow_unsafe_http:
        raise ValueError(
            f"api_url must use https for {host}; set allow_unsafe_http=True only "
            "if the connection stays in a private network"
        )
    LOGGER.warning(
        "Sending the API key unencrypted to %s",
        host,
        extra={"host": host, "port": url.port, "scheme": url.scheme},
    )


def _compress(payload: bytes, level: int) -> tuple[bytes, str]:
    """Compress with zstd if Python has it (from 3.14 on), otherwise with gzip.

    Returns:
        The compressed bytes and the matching ``Content-Encoding``.
    """
    if zstd is not None:
        compressed: bytes = zstd.compress(payload, level)
        return compressed, "zstd"
    return gzip.compress(payload, level), "gzip"


def _retry_delay(attempt: int) -> float:
    """Return the seconds to wait after a failed attempt, longer each time.

    Random, so that uploads that failed together don't all come back together.
    """
    upper = min(_MAX_RETRY_DELAY, 2**attempt)
    return random.uniform(0, upper)  # noqa: S311 - not for security


def _rate_limit_pause(attempt: int, retry_after: str | None) -> float:
    """Return the seconds all uploads wait after a 429.

    The backend usually sends ``Retry-After: 0``, hence the minimum.
    """
    try:
        requested = min(int(retry_after or 0), _MAX_RETRY_DELAY)
    except ValueError:  # the header can also be a date
        requested = 0
    return max(requested, _MIN_RATE_LIMIT_PAUSE + _retry_delay(attempt))


def _format_stats(stats: Counter[tuple[str, Any]]) -> dict[str, int]:
    """Make the stats readable in logs, e.g. ``{"vorgang/stored": 3}``."""
    return {f"{endpoint}/{outcome}": n for (endpoint, outcome), n in stats.items()}


def _log_fields(**fields: str | float | None) -> dict[str, str | float]:
    """Build the ``extra`` of a log record, without the fields that are unknown.

    Only simple values, so that JSON formatters and OTLP exporters can write them.
    """
    return {name: value for name, value in fields.items() if value is not None}


def _to_vorgang(vorgang: Vorgang | WorkingVorgang | ClientVorgang) -> Vorgang:
    """Convert a Vorgang of any kind to the api_model that is uploaded."""
    if isinstance(vorgang, Vorgang):
        # The conversion in the other cases also acts as a validation, but as this
        # is already in an api_model, a validation is needed.
        return Vorgang.model_validate(vorgang.model_dump(warnings=False))
    if isinstance(vorgang, WorkingVorgang):
        return to_api_model(vorgang)
    if isinstance(vorgang, _CLIENT_VORGANG_CLASSES):
        return from_client_model(vorgang)
    raise TypeError(f"upload_vorgang needs a Vorgang, got {type(vorgang).__name__}")


def _to_sitzung(sitzung: Sitzung | WorkingSitzung | ClientSitzung) -> Sitzung:
    """Convert a Sitzung of any kind to the api_model that is uploaded."""
    if isinstance(sitzung, Sitzung):
        # The conversion in the other cases also acts as a validation, but as this
        # is already in an api_model, a validation is needed.
        return Sitzung.model_validate(sitzung.model_dump(warnings=False))
    if isinstance(sitzung, WorkingSitzung):
        return to_api_model(sitzung)
    if isinstance(sitzung, _CLIENT_SITZUNG_CLASSES):
        return from_client_model(sitzung)
    raise TypeError(f"upload_sitzungstag needs Sitzungen, got {type(sitzung).__name__}")


class _ApiKeyAuth(httpx.Auth):
    """Adds the API key to every request."""

    def __init__(self, api_key: SecretStr) -> None:
        self._api_key = api_key

    def auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["X-API-Key"] = self._api_key.get_secret_value()
        yield request
