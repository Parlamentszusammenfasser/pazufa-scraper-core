"""Uploader for sending Vorgänge and Sitzungstage to the backend."""

from __future__ import annotations

import ipaddress
import logging
from typing import Any, Self
from uuid import UUID

import httpx  # noqa: F401
from pydantic import AnyHttpUrl, SecretStr, ValidationError

from ..api_model import Parlament, Sitzung, Vorgang, ApiKeyStatus  # noqa: F401
from ..api_model_working import WorkingSitzung, WorkingVorgang  # noqa: F401
from ..api_convert import (
    _CLIENT_SITZUNG_CLASSES,
    _CLIENT_VORGANG_CLASSES,
    ClientSitzung,
    ClientVorgang,
    from_client_model,
    to_api_model,
)
from collections import Counter
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from .errors import BackendUnavailableError
from .result import UploadOutcome, UploadResult, ValidationOutcome, BackendStatus
from ..api_helpers import UploadValidationError, validate_for_upload, validate_sitzungstag_for_upload
from datetime import date, datetime, timezone, timedelta
import asyncio
import gzip

LOGGER = logging.getLogger(__name__)
_API_VORGANG = "/api/v2/vorgang"
_API_KALENDER = "/api/v2/kalender/{parlament}/{datum}"
_API_AUTH_STATUS = "/api/v2/auth/status"

KEY_EXPIRY_WARNING = timedelta(days = 21)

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


def _format_stats(stats: Counter[tuple[str, Any]]) -> dict[str, int]:
    """Make the stats readable in logs, e.g. ``{"vorgang/stored": 3}``."""
    return {f"{endpoint}/{outcome}": n for (endpoint, outcome), n in stats.items()}


def _to_vorgang(vorgang: Vorgang | WorkingVorgang | ClientVorgang) -> Vorgang:
    """Convert a Vorgang of any kind to the api_model that is uploaded."""
    if isinstance(vorgang, Vorgang):
        # The conversion in the other cases also acts as a validation, but as this is already in an api_model, a validation is needed.
        return Vorgang.model_validate(vorgang.model_dump(warnings=False))
    if isinstance(vorgang, WorkingVorgang):
        return to_api_model(vorgang)
    if isinstance(vorgang, _CLIENT_VORGANG_CLASSES):
        return from_client_model(vorgang)
    raise TypeError(f"upload_Vorgang needs a Vorgang, got {type(vorgang).__name__}")


def _to_sitzung(sitzung: Sitzung | WorkingSitzung | ClientSitzung) -> Sitzung:
    """Convert a Sitzung of any kind to the api_model that is uploaded."""
    if isinstance(sitzung, Sitzung):
        # The conversion in the other cases also acts as a validation, but as this is already in an api_model, a validation is needed.
        return Sitzung.model_validate(sitzung.model_dump(warnings=False))
    if isinstance(sitzung, WorkingSitzung):
        return to_api_model(sitzung)
    if isinstance(sitzung, _CLIENT_SITZUNG_CLASSES):
        return from_client_model(sitzung)
    raise TypeError(
        f"upload_sitzungstag needs Sitzungen, got {type(sitzung).__name__}"
    )


### Helping Classes

class _ApiKeyAuth(httpx.Auth):
    """Adds the API key to every request."""

    def __init__(self, api_key: SecretStr) -> None:
        self._api_key = api_key

    def auth_flow(
        self, request: httpx.Request
    ) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["X-API-Key"] = self._api_key.get_secret_value()
        yield request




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
        timeout_seconds: int = 30,
        max_concurrent_connections: int = 4,
        max_upload_attempts: int = 3,
    ) -> None:
        # private attributes
        self._api_url: AnyHttpUrl = _to_url(api_url)
        _check_url(self._api_url, allow_unsafe_http=allow_unsafe_http)
        self._api_key: SecretStr = _to_secret(api_key)
        self._scraper_id: UUID = _to_uuid(scraper_id)
        self._api_key_status: ApiKeyStatus | None = None
        self._api_key_checks_left = 4
        self._client: httpx.AsyncClient | None = None
        self._compression_stregth: int = 6
        self._max_upload_attempts: int = max_upload_attempts
        self._semaphore = asyncio.Semaphore(max_concurrent_connections)


        # public attributes
        self.enable_compression: bool = enable_compression
        self.timeout_seconds: int = timeout_seconds
        self.max_concurrent_connections: int = max_concurrent_connections
        self.backend_status: BackendStatus = BackendStatus.UNAVAILABLE


        # attributes for metrics
        self.validation_stats: Counter[tuple[str, ValidationOutcome]] = Counter()
        self.upload_stats: Counter[tuple[str, UploadOutcome]] = Counter()


    def _record_key_status(self, status: ApiKeyStatus) -> None:

        first_check = self._api_key_status is None
        self._api_key_status = status
        remaining = status.expires_at - datetime.now(tz=timezone.utc)

        if not first_check or remaining >= KEY_EXPIRY_WARNING:
            return

        if status.is_being_rotated:
            LOGGER.warning(
                "The API key was replaced and stops working on %s, use the new key",
                status.expires_at,
                extra={"expires_at": status.expires_at},
            )

        else:
            LOGGER.warning(
                "The API key expires in %s days, on %s",
                remaining.days,
                status.expires_at,
                extra={"expires_at": status.expires_at, "remaining_days": remaining.days},
            )



    async def check_backend_status(self) -> bool:
        """Check once if an upload to the backend is possible.

        Returns:True if available, False otherwise."""
        if self._client is None:
            raise RuntimeError("Uploader is not open.")
        try:
            response = await self._client.get(_API_AUTH_STATUS, timeout=self.timeout_seconds)
            response.raise_for_status()
            status = ApiKeyStatus.model_validate_json(response.content)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
                self.backend_status = BackendStatus.UNAUTHORIZED
                return False
            if code == httpx.codes.TOO_MANY_REQUESTS:  # it answers, it is only busy
                self.backend_status = BackendStatus.AVAILABLE
                return True
            reason = f"status {code}"
        except (httpx.RequestError, ValidationError) as exc:
            reason = type(exc).__name__
        else:
            self._record_key_status(status)
            self.backend_status = BackendStatus.AVAILABLE
            return True
        LOGGER.warning("Backend not available: %s", reason, extra={"reason": reason})
        self.backend_status = BackendStatus.UNAVAILABLE
        return False




    # Lifetime functions
    async def open(self) -> Self:
        """Create the HTTP client and check connection to API and the API key.

        Returns:
            The uploader itself.

        Raises:
            BackendUnavailableError: If the backend is unavailable or rejects the
                API key. The client is closed again, so `open` can be retried.
            RuntimeError: If the uploader is already open.
        """
        if self._client is not None:
            raise RuntimeError("Uploader is already open")
        self._client = httpx.AsyncClient(
            base_url= str(self._api_url),
            auth=_ApiKeyAuth(self._api_key),
            headers={
                "X-Scraper-ID": str(self._scraper_id),
            },
            timeout = httpx.Timeout(self.timeout_seconds),
            limits=httpx.Limits(max_connections=self.max_concurrent_connections)
        )
        try:
            if not await self.check_backend_status():
                raise BackendUnavailableError(self.backend_status)
        except BaseException:  # also when the task is cancelled
            await self.close()
            raise
        return self

    async def close(self) -> None:
        """Close the HTTP client. Does nothing if the uploader is not open.

        Wait for running uploads first, they would be cut off. The stats stay
        readable afterwards.
        """
        client, self._client = self._client, None
        if client is None:
            return
        await client.aclose()
        LOGGER.info(
            "Uploader closed: uploads=%s validations=%s",
            _format_stats(self.upload_stats),
            _format_stats(self.validation_stats),
            extra={"upload_stats": self.upload_stats, "validation_stats": self.validation_stats},
        )

    async def __aenter__(self) -> Self:
        """Open the uploader, see `open`."""
        return await self.open()

    async def __aexit__(self, *exc_info: object) -> None:
        """Close the uploader, see `close`."""
        await self.close()

    # Upload functions

    async def _send_once(self, path: str, body: bytes) -> None:


    async def _upload(self, payload: bytes, path: str, endpoint:str ) -> UploadResult:

        if self._client is None:
            raise RuntimeError("Uploader is not open.")

        body = payload
        headers = {"Content-Type": "application/json"}
        if self.enable_compression:
            body = await asyncio.to_thread(gzip.compress, payload, self._compression_stregth)
            headers["Content-Encoding"] = "gzip"








        pass


    async def upload_Vorgang(
        self, vorgang: Vorgang | WorkingVorgang | ClientVorgang
    ) -> UploadResult:
        """Upload a Vorgang with all its Stationen and Dokumente.

        The backend merges it into the stored Vorgang if it already knows it.

        Args:
            vorgang: The Vorgang. Working models and objects of the API client are
                converted first.

        Returns:
            What happened, for a successful upload.

        Raises:
            pydantic.ValidationError: If ``vorgang`` can't be converted.
            UploadValidationError: If the backend would reject the Vorgang or
                store it wrongly, see `validate_for_upload`.
            TypeError: If ``vorgang`` is not a Vorgang.
        """
        with self._count_validation("vorgang"):
            obj = _to_vorgang(vorgang)
            validate_for_upload(obj)

        return await self._upload(obj.model_dump_json().encode(), _API_VORGANG)

    async def upload_sitzungstag(
        self,
        parlament: Parlament,
        datum: date,
        sitzungen: Sequence[Sitzung | WorkingSitzung | ClientSitzung],
    ) -> UploadResult:
        """Upload all Sitzungen of one day, replacing the stored day.

        There is no upload for a single Sitzung: the backend deletes stored
        Sitzungen of that day that are not in the list.

        Args:
            parlament: The parliament whose day is replaced.
            datum: The day that is replaced, in UTC.
            sitzungen: All Sitzungen of that day. Different kinds can be mixed.

        Returns:
            What happened, for a successful upload.

        Raises:
            pydantic.ValidationError: If a Sitzung can't be converted.
            UploadValidationError: If the backend would reject or ignore the day
                or parts of it, see `validate_sitzungstag_for_upload`.
            TypeError: If one of ``sitzungen`` is not a Sitzung.
        """
        with self._count_validation("kalender"):
            models = [_to_sitzung(sitzung) for sitzung in sitzungen]
            validate_sitzungstag_for_upload(parlament, datum, models)

        endpoint = _API_KALENDER.format(parlament=parlament, datum=datum.isoformat())
        return await self._upload(models, endpoint)



    @contextmanager
    def _count_validation(self, endpoint: str) -> Generator[None]:
        try:
            yield
        except ValidationError:                  # from pydantic
            self.validation_stats[endpoint, ValidationOutcome.INVALID_MODEL] += 1
            raise
        except UploadValidationError:
            self.validation_stats[endpoint, ValidationOutcome.FAILED_CHECK] += 1
            raise
        self.validation_stats[endpoint, ValidationOutcome.PASSED] += 1


