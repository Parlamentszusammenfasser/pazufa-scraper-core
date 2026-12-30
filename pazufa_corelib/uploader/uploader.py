"""Uploader for sending Vorgänge and Sitzungstage to the backend."""

from __future__ import annotations

import ipaddress
import logging
from typing import Self
from uuid import UUID

import httpx  # noqa: F401
from pydantic import AnyHttpUrl, SecretStr, ValidationError

from ..api_model import Sitzung, Vorgang  # noqa: F401
from ..api_model_working import WorkingSitzung, WorkingVorgang  # noqa: F401
from ..api_convert import to_api_model , from_client_model
from pazufa_corelib.api_client import models as client_models
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from .result import UploadOutcome, UploadResult, ValidationOutcome
from ..api_helpers import UploadValidationError, validate_for_upload, validate_sitzungstag_for_upload

LOGGER = logging.getLogger(__name__)
API_VORGANG = "/api/v2/vorgang"
API_SITZUNG = "/api/v2/sitzung"


### Help Functions


def _to_secret(api_key: str | SecretStr) -> SecretStr:
    """If the api_key is not a SecretStr already it is wrapped as such.

    This is **no** encryption. But in logs the string is displayed as ****.

    There are no checks implemented here, as a wrong API key will be discoverd
    with the first upload. And testing the key would lead to unwrapping the
    SecretStr, if the APIkey would be provided as such.

    Whitespace around a plain string is removed: httpx rejects a key with a line
    break at the end, with an error message that contains the key.
    """
    if not isinstance(api_key, SecretStr):
        return SecretStr(api_key.strip())
    else:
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


### Main Class


class Uploader:
    """Uploads Vorgänge and Sitzungstage to the backend.

    Args:
        api_url: Address of the backend, e.g. ``https://api.example.com``.
        api_key: API key with the ``collector`` scope.
        scraper_id: Id of the scraper, sent with every upload.
        allow_unsafe_http: Allow http for hosts other than the local machine. The
            API key is then sent unencrypted, so only use it in a private network,
            e.g. between Docker containers.

    Raises:
        ValueError: If ``api_url`` is invalid, contains a username or password, or
            would send the API key unencrypted, or if ``scraper_id`` is not a UUID.
    """

    def __init__(
        self,
        api_url: str | AnyHttpUrl,
        api_key: str | SecretStr,
        scraper_id: str | UUID,
        *,
        allow_unsafe_http: bool = False,
        enable_compression: bool = True,
    ) -> None:
        self._api_url: AnyHttpUrl = _to_url(api_url)
        _check_url(self._api_url, allow_unsafe_http=allow_unsafe_http)
        self._api_key: SecretStr = _to_secret(api_key)
        self._scraper_id: UUID = _to_uuid(scraper_id)
        self._enable_compression: bool = enable_compression

        self.client: httpx.AsyncClient | None = None
        self.validation_stats: Counter[tuple[str, ValidationOutcome]] = Counter()
        self.upload_stats: Counter[tuple[str, UploadOutcome]] = Counter()

    # Lifetime functions
    def open(self):



    def close(self):


    # Upload functions

    async def _upload(self, obj, api_endpoint: str) -> UploadResult:
        pass


    async def upload_Vorgang(self, vorgang: Vorgang | WorkingVorgang | client_models.Vorgang ) -> UploadResult:
        if isinstance(vorgang, Vorgang):
            obj = Vorgang.model_validate(vorgang)

            # as part of the conversions the obj is validated
        elif isinstance(vorgang, WorkingVorgang):
            obj = to_api_model(vorgang)
        elif isinstance(vorgang, client_models.Vorgang):
            obj = from_client_model(vorgang)
        else:
            raise TypeError(f"upload_vorgang needs a Vorgang, got {type(vorgang).__name__}")


    @contextmanager
    def _count_validation(self, endpoint: str) -> Iterator[None]:
        try:
            yield
        except ValidationError:                  # from pydantic
            self.validation_stats[endpoint, ValidationOutcome.INVALID_MODEL] += 1
            raise
        except UploadValidationError:
            self.validation_stats[endpoint, ValidationOutcome.FAILED_CHECK] += 1
            raise
        self.validation_stats[endpoint, ValidationOutcome.PASSED] += 1


