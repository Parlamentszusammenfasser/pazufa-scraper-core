"""Uploader for sending Vorgänge and Sitzungstage to the backend."""

from __future__ import annotations

import asyncio
import gzip
import ipaddress
import logging
import random
import time
from collections import Counter
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Self
from uuid import UUID

import httpx
from pydantic import AnyHttpUrl, SecretStr, TypeAdapter, ValidationError

from ..api_convert import (
    _CLIENT_SITZUNG_CLASSES,
    _CLIENT_VORGANG_CLASSES,
    ClientSitzung,
    ClientVorgang,
    from_client_model,
    to_api_model,
)
from ..api_helpers import (
    UploadValidationError,
    validate_for_upload,
    validate_sitzungstag_for_upload,
)
from ..api_model import ApiKeyStatus, Parlament, Sitzung, Vorgang
from ..api_model_working import WorkingSitzung, WorkingVorgang
from .errors import BackendUnavailableError, classify_response, error_from_result
from .result import BackendStatus, UploadOutcome, UploadResult, ValidationOutcome

try:
    from compression import zstd  # ty: ignore[import-not-found]
except ImportError:  # Python before 3.14, or built without zstd
    zstd = None

LOGGER = logging.getLogger(__name__)
_API_VORGANG = "/api/v2/vorgang"
_API_KALENDER = "/api/v2/kalender/{parlament}/{datum}"
_API_AUTH_STATUS = "/api/v2/auth/status"

_MAX_RETRY_DELAY = 60
_MIN_RATE_LIMIT_PAUSE = 1.0
_MAX_CHECK_INTERVAL = 30.0
_SITZUNGEN = TypeAdapter(list[Sitzung])

KEY_EXPIRY_WARNING = timedelta(days=21)

### Help Functions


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
            e.g. between Docker containers. Proxies from environment variables such
            as ``HTTP_PROXY`` are only used for https.
        enable_compression: Compress the JSON, with zstd from Python 3.14 on and
            with gzip before. Turn it off to read the requests while debugging.
        timeout_seconds: Longest wait for connecting, and for each piece of data
            sent or received. Not a limit for the whole request.
        max_concurrent_connections: How many requests may run at the same time.
        max_upload_attempts: How often an upload is sent at most, including the
            first time. Only temporary failures are repeated.
        max_outage_seconds: How long uploads wait for the backend to come back.
            Counted from the start of the outage and shared by all uploads:
            afterwards each one fails after its first attempt, until the backend
            is available again.

    Attributes:
        backend_status: Result of the latest `check_backend_status`.
        validation_stats: Number of checked objects by endpoint (``vorgang`` or
            ``kalender``) and `ValidationOutcome`. Never reset.
        upload_stats: Number of uploads by endpoint and `UploadOutcome`. Retries
            are not counted. Never reset.

    Raises:
        ValueError: If ``api_url`` is invalid, contains a username or password, or
            would send the API key unencrypted, if ``api_key`` is empty, or if
            ``scraper_id`` is not a UUID.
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
        max_outage_seconds: int = 300,
    ) -> None:
        # private attributes
        self._api_url: AnyHttpUrl = _to_url(api_url)
        _check_url(self._api_url, allow_unsafe_http=allow_unsafe_http)
        self._api_key: SecretStr = _to_secret(api_key)
        self._scraper_id: UUID = _to_uuid(scraper_id)
        self._api_key_status: ApiKeyStatus | None = None
        self._api_key_checks_left = 4
        self._client: httpx.AsyncClient | None = None
        self._compression_strength: int = 6
        self._max_upload_attempts: int = max_upload_attempts
        self._max_outage_seconds: int = max_outage_seconds
        # Created in `open`: both belong to the event loop they are first used in.
        self._semaphore: asyncio.Semaphore
        self._outage_lock: asyncio.Lock

        # shared by all uploads, times are those of time.monotonic()
        self._paused_until: float = 0.0
        self._outage_started: float | None = None
        self._finished_waits: int = 0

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
                extra={
                    "expires_at": status.expires_at,
                    "remaining_days": remaining.days,
                },
            )

    async def check_backend_status(self) -> bool:
        """Check once if an upload to the backend is possible.

        The result is also stored in ``backend_status``, which tells whether the
        backend is unavailable or rejects the API key.

        Returns:
            True if available, False otherwise.

        Raises:
            RuntimeError: If the uploader is not open.
        """
        if self._client is None:
            raise RuntimeError("Uploader is not open.")
        try:
            response = await self._client.get(
                _API_AUTH_STATUS, timeout=self.timeout_seconds
            )
            response.raise_for_status()
            status = ApiKeyStatus.model_validate_json(response.content)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
                self._set_status(BackendStatus.UNAUTHORIZED)
                return False
            if code == httpx.codes.TOO_MANY_REQUESTS:  # it answers, it is only busy
                self._set_status(BackendStatus.AVAILABLE)
                return True
            reason = f"status {code}"
        except (httpx.RequestError, ValidationError) as exc:
            reason = type(exc).__name__
        else:
            self._record_key_status(status)
            self._set_status(BackendStatus.AVAILABLE)
            return True
        LOGGER.warning("Backend not available: %s", reason, extra={"reason": reason})
        self._set_status(BackendStatus.UNAVAILABLE)
        return False

    def _set_status(self, status: BackendStatus) -> None:
        self.backend_status = status
        if status is not BackendStatus.UNAVAILABLE:
            self._outage_started = None  # the next outage is a new one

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
        self._semaphore = asyncio.Semaphore(self.max_concurrent_connections)
        self._outage_lock = asyncio.Lock()
        self._client = httpx.AsyncClient(
            base_url=str(self._api_url),
            auth=_ApiKeyAuth(self._api_key),
            headers={
                "X-Scraper-ID": str(self._scraper_id),
            },
            timeout=httpx.Timeout(self.timeout_seconds),
            limits=httpx.Limits(max_connections=self.max_concurrent_connections),
            # A proxy from HTTP_PROXY would receive the API key unencrypted.
            trust_env=self._api_url.scheme == "https",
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
        uploads = _format_stats(self.upload_stats)
        validations = _format_stats(self.validation_stats)
        LOGGER.info(
            "Uploader closed: uploads=%s validations=%s",
            uploads,
            validations,
            extra={"upload_stats": uploads, "validation_stats": validations},
        )

    async def __aenter__(self) -> Self:
        """Open the uploader, see `open`."""
        return await self.open()

    async def __aexit__(self, *exc_info: object) -> None:
        """Close the uploader, see `close`."""
        await self.close()

    # Upload functions

    async def _wait_until_available(self) -> bool:
        """Wait until the backend can answer uploads again.

        Only one upload asks the backend, the others wait for its result.

        Returns:
            False if the outage lasts longer than ``max_outage_seconds``. True
            otherwise, also if the API key is rejected: the next attempt then
            fails with the matching error.
        """
        finished_waits = self._finished_waits
        async with self._outage_lock:
            if self._finished_waits == finished_waits:
                await self._ask_until_available()
                self._finished_waits += 1
            return self.backend_status is not BackendStatus.UNAVAILABLE

    async def _ask_until_available(self) -> None:
        """Check the backend until it answers or the outage lasts too long."""
        interval = 1.0
        while True:
            started = self._outage_started  # a successful check resets it
            await self.check_backend_status()
            now = time.monotonic()
            if self.backend_status is not BackendStatus.UNAVAILABLE:
                if started is not None:
                    LOGGER.info("Backend answers again after %.0f s", now - started)
                return
            if self._outage_started is None:
                self._outage_started = now
            remaining = self._outage_started + self._max_outage_seconds - now
            if remaining <= 0:
                return
            await asyncio.sleep(min(interval, remaining))
            interval = min(interval * 2, _MAX_CHECK_INTERVAL)

    def _pause_uploads(self, seconds: float) -> None:
        """Let all uploads wait before their next request."""
        self._paused_until = max(self._paused_until, time.monotonic() + seconds)
        LOGGER.warning("Rate limit reached, all uploads pause for %.1f s", seconds)

    async def _wait_for_pause(self) -> None:
        # A loop, because another 429 can extend the pause in the meantime.
        while (remaining := self._paused_until - time.monotonic()) > 0:  # noqa: ASYNC110
            await asyncio.sleep(remaining)

    async def _send_once(
        self, path: str, body: bytes, headers: dict[str, str], attempt: int
    ) -> tuple[UploadOutcome, int | None, str]:
        """Send one request and classify the answer."""
        async with self._semaphore:
            # Holding the slot is fine here, the pause applies to all uploads.
            await self._wait_for_pause()
            if self._client is None:  # closed while waiting
                raise RuntimeError("Uploader is not open.")
            try:
                response = await self._client.put(path, content=body, headers=headers)
            except httpx.RequestError as exc:
                LOGGER.warning("Upload got no response: %s", type(exc).__name__)
                return UploadOutcome.UNAVAILABLE, None, ""
            outcome = classify_response(response.status_code, response.text)
            if outcome is not UploadOutcome.UNAVAILABLE:
                self._outage_started = None  # the next outage is a new one
            if outcome is UploadOutcome.RATE_LIMITED:
                retry_after = response.headers.get("Retry-After")
                self._pause_uploads(_rate_limit_pause(attempt, retry_after))
        return outcome, response.status_code, response.text

    async def _upload(self, payload: bytes, path: str, endpoint: str) -> UploadResult:
        """Send the JSON, with retries, and count the upload once.

        Args:
            payload: The JSON, uncompressed.
            path: Path of the endpoint, with all placeholders filled in.
            endpoint: Short name of the endpoint for the result and the stats.

        Returns:
            What happened, for a successful upload.

        Raises:
            UploadError: If the backend did not store it.
            RuntimeError: If the uploader is not open.
        """
        if self._client is None:
            raise RuntimeError("Uploader is not open.")

        body = payload
        headers = {"Content-Type": "application/json"}
        compressed = self.enable_compression
        if compressed:
            body, headers["Content-Encoding"] = await asyncio.to_thread(
                _compress, payload, self._compression_strength
            )

        start = time.monotonic()
        attempt = 1
        while True:
            outcome, status_code, text = await self._send_once(
                path, body, headers, attempt
            )
            if not outcome.retryable or attempt >= self._max_upload_attempts:
                break
            LOGGER.warning(
                "Upload to %s failed: %s (%s), attempt %s of %s",
                endpoint,
                outcome,
                status_code or "no response",
                attempt,
                self._max_upload_attempts,
            )
            # After a 429, `_send_once` waits for the shared pause.
            if outcome is UploadOutcome.UNAVAILABLE:
                if not await self._wait_until_available():
                    break
                # The backend works, so it may be this object that fails.
                await asyncio.sleep(_retry_delay(attempt))
            attempt += 1

        result = UploadResult(
            endpoint=endpoint,
            outcome=outcome,
            status_code=status_code,
            attempts=attempt,
            duration_seconds=time.monotonic() - start,
            payload_bytes=len(payload),
            sent_bytes=len(body),
            compressed=compressed,
        )
        self.upload_stats[endpoint, outcome] += 1
        if not outcome.success:
            raise error_from_result(result, payload=payload, response_body=text)
        return result

    async def upload_vorgang(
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
            UploadError: If the backend did not store it.
            RuntimeError: If the uploader is not open.
        """
        with self._count_validation("vorgang"):
            obj = _to_vorgang(vorgang)
            validate_for_upload(obj)

        payload = obj.model_dump_json().encode()
        return await self._upload(payload, _API_VORGANG, "vorgang")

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
            UploadError: If the backend did not store it.
            RuntimeError: If the uploader is not open.
        """
        with self._count_validation("kalender"):
            models = [_to_sitzung(sitzung) for sitzung in sitzungen]
            validate_sitzungstag_for_upload(parlament, datum, models)

        # Unlike the models, a TypeAdapter does not leave out None by default.
        payload = _SITZUNGEN.dump_json(models, exclude_none=True)
        path = _API_KALENDER.format(parlament=parlament, datum=datum.isoformat())
        return await self._upload(payload, path, "kalender")

    @contextmanager
    def _count_validation(self, endpoint: str) -> Generator[None]:
        try:
            yield
        except ValidationError:  # from pydantic
            self.validation_stats[endpoint, ValidationOutcome.INVALID_MODEL] += 1
            raise
        except UploadValidationError:
            self.validation_stats[endpoint, ValidationOutcome.FAILED_CHECK] += 1
            raise
        self.validation_stats[endpoint, ValidationOutcome.PASSED] += 1
