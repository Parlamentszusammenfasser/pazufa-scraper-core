"""Tests for the Uploader, with a mocked backend."""

import asyncio
import contextlib
import gzip
import json
import logging
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import AnyHttpUrl, SecretStr, TypeAdapter, ValidationError

from pazufa_corelib.api_client import models as client_models
from pazufa_corelib.api_convert import to_api_model
from pazufa_corelib.api_helpers import UploadValidationError
from pazufa_corelib.api_model import (
    Parlament,
    Sitzung,
    Stationstyp,
    Vorgang,
    Vorgangstyp,
)
from pazufa_corelib.api_model_working import (
    WorkingAutor,
    WorkingGremium,
    WorkingSitzung,
    WorkingStation,
    WorkingTop,
    WorkingVorgang,
)
from pazufa_corelib.uploader import (
    BackendStatus,
    BackendUnavailableError,
    UploadAuthError,
    UploadConflictError,
    Uploader,
    UploadError,
    UploadOutcome,
    ValidationOutcome,
)
from pazufa_corelib.uploader import _helpers as helpers_module
from pazufa_corelib.uploader import uploader as uploader_module

UPLOADER_LOGGER = "pazufa_corelib.uploader"
API_KEY = "test-key"  # pragma: allowlist secret


def _uploader(
    api_url: str | AnyHttpUrl,
    api_key: str | SecretStr = API_KEY,
    *,
    allow_unsafe_http: bool = False,
) -> Uploader:
    return Uploader(api_url, api_key, uuid4(), allow_unsafe_http=allow_unsafe_http)


@pytest.mark.parametrize(
    "api_url",
    [
        "https://api.example.com",
        "https://api.example.com/path",
        AnyHttpUrl("https://api.example.com"),
        "http://localhost:8080",
        "HTTP://LOCALHOST",
        "http://backend.localhost",
        "http://127.0.0.1:8080",
        "http://[::1]:8080",
    ],
)
def test_accepts_https_and_local_http(
    api_url: str | AnyHttpUrl, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=UPLOADER_LOGGER):
        _uploader(api_url)
    assert not caplog.records


@pytest.mark.parametrize(
    "api_url",
    [
        "http://api.example.com",
        "http://localhost.example.com",
        "http://192.168.1.20",
        "http://0.0.0.0",
        "http://backend:8080",
        "http://host.docker.internal",
    ],
)
def test_rejects_http_for_other_hosts(api_url: str) -> None:
    with pytest.raises(ValueError, match="must use https"):
        _uploader(api_url)


@pytest.mark.parametrize(
    "api_url",
    ["ftp://api.example.com", "api.example.com", "127.0.0.1:8080", "https://", ""],
)
@pytest.mark.parametrize("allow_unsafe_http", [False, True])
def test_rejects_invalid_urls(api_url: str, allow_unsafe_http: bool) -> None:
    with pytest.raises(ValueError, match="api_url is invalid"):
        _uploader(api_url, allow_unsafe_http=allow_unsafe_http)


@pytest.mark.parametrize("url", ["https://{}@a.example", "ftp://{}@a.example"])
def test_never_shows_a_password_from_the_url(url: str) -> None:
    # Built beforehand: the traceback also shows the source line of the call.
    api_url = url.format("user:hunter2")
    with pytest.raises(ValueError) as exc_info:
        _uploader(api_url)
    assert "hunter2" not in "".join(traceback.format_exception(exc_info.value))


@pytest.mark.parametrize("credentials", ["user", "user:hunter2", ":hunter2"])
@pytest.mark.parametrize("host", ["https://{}@a.example", "http://{}@localhost"])
def test_rejects_credentials_in_the_url(host: str, credentials: str) -> None:
    with pytest.raises(ValueError, match="must not contain a username or password"):
        _uploader(host.format(credentials), allow_unsafe_http=True)


def test_allowed_unsafe_http_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=UPLOADER_LOGGER):
        _uploader("http://backend:8080", allow_unsafe_http=True)

    (record,) = caplog.records
    fields = vars(record)
    assert (fields["host"], fields["port"], fields["scheme"]) == (
        "backend",
        8080,
        "http",
    )
    assert API_KEY not in str(fields)


@pytest.mark.parametrize("api_key", [API_KEY, f" {API_KEY}\n", SecretStr(API_KEY)])
def test_api_key_is_hidden(api_key: str | SecretStr) -> None:
    uploader = _uploader("https://api.example.com", api_key)
    assert uploader._api_key.get_secret_value() == API_KEY
    assert API_KEY not in repr(vars(uploader))


SCRAPER_ID = UUID("7d3c1f0a-5b1e-4c53-9f0e-2a6d8c4b1e90")


@pytest.mark.parametrize("api_key", ["", " \n", SecretStr(""), None])
def test_rejects_an_empty_api_key(api_key: Any) -> None:
    with pytest.raises(ValueError, match="api_key is empty"):
        _uploader("https://api.example.com", api_key)


@pytest.mark.parametrize(
    "scraper_id", [SCRAPER_ID, str(SCRAPER_ID), f" {str(SCRAPER_ID).upper()}\n"]
)
def test_scraper_id_becomes_a_uuid(scraper_id: str | UUID) -> None:
    uploader = Uploader("https://api.example.com", API_KEY, scraper_id)
    assert uploader._scraper_id == SCRAPER_ID


@pytest.mark.parametrize("scraper_id", ["", "nrw", str(SCRAPER_ID)[:-1], None])
def test_rejects_scraper_id_that_is_no_uuid(scraper_id: Any) -> None:
    with pytest.raises(ValueError, match="scraper_id is not a valid UUID"):
        Uploader("https://api.example.com", API_KEY, scraper_id)


def _key_status(days: int = 100, *, rotated: bool = False) -> httpx.Response:
    expires_at = datetime.now(UTC) + timedelta(days=days, hours=1)
    return httpx.Response(
        200,
        json={
            "expires_at": expires_at.isoformat(),
            "is_being_rotated": rotated,
            "scope": "collector",
        },
    )


def _mock_backend(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    """Answer all requests of the uploader's client with the handler."""
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "AsyncClient", client)


@pytest.mark.asyncio
async def test_open_checks_the_backend_and_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _key_status()

    _mock_backend(monkeypatch, handler)
    uploader = _uploader("https://api.example.com/path")

    async with uploader as opened:
        assert opened is uploader
        assert uploader.backend_status is BackendStatus.AVAILABLE
        with pytest.raises(RuntimeError, match="already open"):
            await uploader.open()

    assert [str(r.url) for r in requests] == [
        "https://api.example.com/path/api/v2/auth/status"
    ]
    assert requests[0].headers["X-API-Key"] == API_KEY
    assert UUID(requests[0].headers["X-Scraper-Id"])
    with pytest.raises(RuntimeError, match="not open"):
        await uploader.check_backend_status()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.Response(401), BackendStatus.UNAUTHORIZED),
        (httpx.Response(403), BackendStatus.UNAUTHORIZED),
        (httpx.Response(404), BackendStatus.UNAVAILABLE),
        (httpx.Response(503), BackendStatus.UNAVAILABLE),
        (httpx.Response(200, text="<html>"), BackendStatus.UNAVAILABLE),
        (httpx.ConnectError("refused"), BackendStatus.UNAVAILABLE),
        (httpx.ReadTimeout("slow"), BackendStatus.UNAVAILABLE),
    ],
)
async def test_failed_open_closes_the_client_and_can_be_retried(
    monkeypatch: pytest.MonkeyPatch,
    answer: httpx.Response | Exception,
    expected: BackendStatus,
) -> None:
    answers = [answer, _key_status()]

    def handler(_: httpx.Request) -> httpx.Response:
        current = answers.pop(0)
        if isinstance(current, Exception):
            raise current
        return current

    _mock_backend(monkeypatch, handler)
    uploader = _uploader("https://api.example.com")

    with pytest.raises(BackendUnavailableError) as exc_info:
        await uploader.open()
    assert exc_info.value.status is expected
    assert uploader._client is None

    await uploader.open()
    assert uploader.backend_status is BackendStatus.AVAILABLE
    await uploader.close()


@pytest.mark.asyncio
async def test_open_accepts_a_busy_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_backend(monkeypatch, lambda _: httpx.Response(429))

    async with _uploader("https://api.example.com") as uploader:
        assert uploader.backend_status is BackendStatus.AVAILABLE


@pytest.mark.asyncio
async def test_cancelled_open_closes_the_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()

    async def handler(_: httpx.Request) -> httpx.Response:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError("never reached")

    _mock_backend(monkeypatch, handler)
    uploader = _uploader("https://api.example.com")
    task = asyncio.create_task(uploader.open())
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert uploader._client is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("days", "rotated", "expected"),
    [
        (100, False, []),
        (21, False, []),
        (20, False, ["The API key expires in 20 days"]),
        (1, True, ["The API key was replaced"]),
    ],
)
async def test_warns_once_if_the_key_expires_soon(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    days: int,
    rotated: bool,
    expected: list[str],
) -> None:
    _mock_backend(monkeypatch, lambda _: _key_status(days, rotated=rotated))

    with caplog.at_level(logging.WARNING, logger=UPLOADER_LOGGER):
        async with _uploader("https://api.example.com") as uploader:
            await uploader.check_backend_status()

    assert len(caplog.messages) == len(expected)
    for message, start in zip(caplog.messages, expected, strict=True):
        assert message.startswith(start)


@pytest.mark.asyncio
async def test_api_key_expiry_is_known_after_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = [_key_status(10), httpx.Response(503), _key_status(50)]
    expected = [
        datetime.fromisoformat(answer.json()["expires_at"])
        for answer in (answers[0], answers[2])
    ]
    _mock_backend(monkeypatch, lambda _: answers.pop(0))
    uploader = _uploader("https://api.example.com")
    assert uploader.api_key_expires_at is None

    async with uploader:
        assert uploader.api_key_expires_at == expected[0]
        assert not await uploader.check_backend_status()
        assert uploader.api_key_expires_at == expected[0]
        assert await uploader.check_backend_status()
        assert uploader.api_key_expires_at == expected[1]


@pytest.mark.asyncio
async def test_close_logs_the_stats_once_and_keeps_them(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _mock_backend(monkeypatch, lambda _: _key_status())
    uploader = _uploader("https://api.example.com")

    with caplog.at_level(logging.INFO, logger=UPLOADER_LOGGER):
        await uploader.close()  # never opened
        await uploader.open()
        uploader.upload_stats["vorgang", UploadOutcome.STORED] += 3
        await uploader.close()
        await uploader.close()

    assert caplog.messages == [
        "Uploader closed: uploads={'vorgang/stored': 3} validations={}"
    ]
    # JSON log formatters can't write tuples as keys.
    extra = caplog.records[0].__dict__["upload_stats"]
    assert json.dumps(extra) == '{"vorgang/stored": 3}'
    assert uploader.upload_stats["vorgang", UploadOutcome.STORED] == 3


TERMIN = datetime.now(UTC).replace(hour=9, minute=30) + timedelta(days=1)


def _sitzung(**changes: Any) -> WorkingSitzung:
    fields: dict[str, Any] = {
        "gremium": WorkingGremium(
            name="plenum", parlament=Parlament.NW, wahlperiode=18
        ),
        "nummer": 7,
        "public": True,
        "termin": TERMIN,
        "tops": [WorkingTop(nummer=1, titel="TOP 1")],
    }
    return WorkingSitzung(**fields | changes)


def _uploader_without_upload(monkeypatch: pytest.MonkeyPatch) -> tuple[Uploader, Any]:
    uploader = _uploader("https://api.example.com")
    upload = AsyncMock()
    monkeypatch.setattr(uploader, "_upload", upload)
    return uploader, upload


@pytest.mark.asyncio
async def test_sitzungstag_is_converted_and_sent_as_one_upload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uploader, upload = _uploader_without_upload(monkeypatch)
    strict = to_api_model(_sitzung(nummer=8))
    client = client_models.KalDateGetResponse200Item.from_dict(
        strict.model_dump(mode="json")
    )

    result = await uploader.upload_sitzungstag(
        Parlament.NW, TERMIN.date(), [_sitzung(), strict, client]
    )

    assert result is upload.return_value
    upload.assert_awaited_once()
    payload, path, endpoint = upload.await_args.args
    assert path == f"/api/v2/kalender/NW/{TERMIN:%Y-%m-%d}"
    assert endpoint == "kalender"
    assert b"null" not in payload
    models = TypeAdapter(list[Sitzung]).validate_json(payload)
    assert [model.nummer for model in models] == [7, 8, 8]
    assert models[1] == strict
    assert uploader.validation_stats == {("kalender", ValidationOutcome.PASSED): 1}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sitzungen", "error", "outcome"),
    [
        ([], UploadValidationError, ValidationOutcome.FAILED_CHECK),
        (
            [_sitzung(), _sitzung(termin=TERMIN + timedelta(days=1))],
            UploadValidationError,
            ValidationOutcome.FAILED_CHECK,
        ),
        (
            [_sitzung(), _sitzung(nummer=None)],
            ValidationError,
            ValidationOutcome.INVALID_MODEL,
        ),
        ([_sitzung(), "Sitzung"], TypeError, None),
    ],
)
async def test_invalid_sitzungstag_is_not_sent(
    monkeypatch: pytest.MonkeyPatch,
    sitzungen: list[Any],
    error: type[Exception],
    outcome: ValidationOutcome | None,
) -> None:
    uploader, upload = _uploader_without_upload(monkeypatch)

    with pytest.raises(error):
        await uploader.upload_sitzungstag(Parlament.NW, TERMIN.date(), sitzungen)

    upload.assert_not_called()
    expected = {("kalender", outcome): 1} if outcome else {}
    assert uploader.validation_stats == expected


def _vorgang(zp_start: datetime | None = None, **changes: Any) -> WorkingVorgang:
    gremium = WorkingGremium(name="plenum", parlament=Parlament.NW, wahlperiode=18)
    station = WorkingStation(
        typ=Stationstyp.preparl_formvs, gremium=gremium, zp_start=zp_start, dokumente=[]
    )
    fields: dict[str, Any] = {
        "api_id": uuid4(),
        "initiatoren": [WorkingAutor(organisation="Landesregierung")],
        "stationen": [station],
        "titel": "Gesetz zur Testung",
        "typ": Vorgangstyp.bu_einspruch_inibreg,
        "verfassungsaendernd": False,
        "wahlperiode": 18,
    }
    return WorkingVorgang(**fields | changes)


PAST = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)


def _client_vorgang(client_class: Any) -> Any:
    data = to_api_model(_vorgang(PAST)).model_dump(mode="json")
    return client_class.from_dict(data)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "vorgang",
    [
        _vorgang(PAST),
        to_api_model(_vorgang(PAST)),
        _client_vorgang(client_models.Vorgang),
        _client_vorgang(client_models.VorgangGetResponse200Item),
    ],
)
async def test_vorgang_is_converted_counted_and_sent(
    monkeypatch: pytest.MonkeyPatch, vorgang: Any
) -> None:
    uploader, upload = _uploader_without_upload(monkeypatch)

    result = await uploader.upload_vorgang(vorgang)

    assert result is upload.return_value
    upload.assert_awaited_once()
    payload, path, endpoint = upload.await_args.args
    assert (path, endpoint) == ("/api/v2/vorgang", "vorgang")
    assert b"null" not in payload
    assert Vorgang.model_validate_json(payload).titel == "Gesetz zur Testung"
    assert uploader.validation_stats == {("vorgang", ValidationOutcome.PASSED): 1}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("vorgang", "error", "outcome"),
    [
        (_vorgang(None), UploadValidationError, ValidationOutcome.FAILED_CHECK),
        (_vorgang(PAST, titel=None), ValidationError, ValidationOutcome.INVALID_MODEL),
        ("Vorgang", TypeError, None),
    ],
)
async def test_invalid_vorgang_is_not_sent(
    monkeypatch: pytest.MonkeyPatch,
    vorgang: Any,
    error: type[Exception],
    outcome: ValidationOutcome | None,
) -> None:
    uploader, upload = _uploader_without_upload(monkeypatch)

    with pytest.raises(error):
        await uploader.upload_vorgang(vorgang)

    upload.assert_not_called()
    expected = {("vorgang", outcome): 1} if outcome else {}
    assert uploader.validation_stats == expected


def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the delay in both modules that look it up."""
    for module in (uploader_module, helpers_module):
        monkeypatch.setattr(module, "_retry_delay", lambda _: 0)


Answer = httpx.Response | Exception


def _mock_uploads(
    monkeypatch: pytest.MonkeyPatch, answers: list[Answer]
) -> list[httpx.Request]:
    """Answer the uploads one after another, without waiting between retries."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return _key_status()
        requests.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    _mock_backend(monkeypatch, handler)
    _no_retry_delay(monkeypatch)
    monkeypatch.setattr(helpers_module, "_MIN_RATE_LIMIT_PAUSE", 0)
    return requests


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["zstd", "gzip", None])
async def test_upload_sends_the_json(
    monkeypatch: pytest.MonkeyPatch, encoding: str | None
) -> None:
    decompress: Callable[[bytes], bytes] = bytes
    if encoding == "zstd":
        zstd = pytest.importorskip("compression.zstd", reason="needs Python 3.14")
        decompress = zstd.decompress
    elif encoding == "gzip":  # as on Python before 3.14
        monkeypatch.setattr(helpers_module, "zstd", None)
        decompress = gzip.decompress
    requests = _mock_uploads(monkeypatch, [httpx.Response(201)])
    vorgang = to_api_model(_vorgang(PAST))
    payload = vorgang.model_dump_json().encode()

    async with _uploader("https://api.example.com") as uploader:
        uploader.enable_compression = encoding is not None
        result = await uploader.upload_vorgang(vorgang)

    [request] = requests
    assert request.method == "PUT"
    assert str(request.url) == "https://api.example.com/api/v2/vorgang"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers.get("Content-Encoding") == encoding
    assert request.headers["X-API-Key"] == API_KEY
    assert decompress(request.content) == payload
    assert (result.endpoint, result.outcome) == ("vorgang", UploadOutcome.STORED)
    assert (result.status_code, result.error_type, result.attempts) == (201, None, 1)
    assert result.payload_bytes == len(payload)
    assert result.sent_bytes == len(request.content)
    assert result.compressed is (encoding is not None)


@pytest.mark.asyncio
async def test_temporary_failures_are_retried_and_counted_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    requests = _mock_uploads(
        monkeypatch,
        [httpx.Response(503), httpx.ReadTimeout("slow"), httpx.Response(304)],
    )

    async with _uploader("https://api.example.com") as uploader:
        with caplog.at_level(logging.WARNING, logger=UPLOADER_LOGGER):
            result = await uploader.upload_vorgang(_vorgang(PAST))

    assert result.outcome is UploadOutcome.UNCHANGED
    assert result.attempts == len(requests) == 3
    assert len({request.content for request in requests}) == 1
    assert uploader.upload_stats == {("vorgang", UploadOutcome.UNCHANGED): 1}
    assert result.error_type is None  # of the last attempt, which got an answer
    assert "unavailable (503), attempt 1 of 3" in caplog.messages[0]
    assert "ReadTimeout" in caplog.messages[1]


def _extra(record: logging.LogRecord) -> dict[str, Any]:
    """Return the fields that a log call added with ``extra``."""
    standard = {*logging.makeLogRecord({}).__dict__, "message", "asctime"}
    return {k: v for k, v in record.__dict__.items() if k not in standard}


@pytest.mark.asyncio
async def test_retry_logs_have_fields_that_name_the_vorgang(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _mock_uploads(
        monkeypatch,
        [httpx.Response(429), httpx.ReadTimeout("slow"), httpx.Response(201)],
    )
    vorgang = to_api_model(_vorgang(PAST))

    async with _uploader("https://api.example.com") as uploader:
        with caplog.at_level(logging.WARNING, logger=UPLOADER_LOGGER):
            await uploader.upload_vorgang(vorgang)

    common = {"endpoint": "vorgang", "api_id": str(vorgang.api_id)}
    extras = [_extra(record) for record in caplog.records]
    # Fields without a value are left out, OTLP attributes can't be None.
    assert extras == [
        {**common, "pause_seconds": 0},
        {
            **common,
            "outcome": "rate_limited",
            "status_code": 429,
            "attempt": 1,
            "max_attempts": 3,
        },
        {**common, "attempt": 2, "error_type": "ReadTimeout"},
        {
            **common,
            "outcome": "unavailable",
            "error_type": "ReadTimeout",
            "attempt": 2,
            "max_attempts": 3,
        },
    ]
    assert json.loads(json.dumps(extras)) == extras


@pytest.mark.asyncio
async def test_retry_logs_name_the_sitzungstag(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _mock_uploads(monkeypatch, [httpx.Response(503), httpx.Response(201)])

    async with _uploader("https://api.example.com") as uploader:
        with caplog.at_level(logging.WARNING, logger=UPLOADER_LOGGER):
            await uploader.upload_sitzungstag(Parlament.NW, TERMIN.date(), [_sitzung()])

    [record] = caplog.records
    extra = _extra(record)
    assert (extra["endpoint"], extra["parlament"]) == ("kalender", "NW")
    assert extra["datum"] == f"{TERMIN:%Y-%m-%d}"


@pytest.mark.asyncio
async def test_upload_without_a_response_keeps_the_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cause = httpx.ConnectTimeout("slow")
    _mock_uploads(monkeypatch, [httpx.Response(503), httpx.Response(503), cause])

    async with _uploader("https://api.example.com") as uploader:
        with pytest.raises(UploadError) as exc_info:
            await uploader.upload_vorgang(_vorgang(PAST))

    assert exc_info.value.__cause__ is cause
    assert exc_info.value.result.error_type == "ConnectTimeout"
    assert exc_info.value.result.status_code is None
    assert API_KEY not in "".join(traceback.format_exception(exc_info.value))


@pytest.mark.asyncio
async def test_failed_upload_with_a_response_has_no_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers: list[Answer] = [httpx.ReadTimeout("slow"), httpx.Response(400)]
    _mock_uploads(monkeypatch, answers)

    async with _uploader("https://api.example.com") as uploader:
        with pytest.raises(UploadError) as exc_info:
            await uploader.upload_vorgang(_vorgang(PAST))

    assert exc_info.value.__cause__ is None
    assert exc_info.value.result.error_type is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        (201, BackendStatus.AVAILABLE),
        (409, BackendStatus.AVAILABLE),
        (401, BackendStatus.UNAUTHORIZED),
        (403, BackendStatus.UNAUTHORIZED),
    ],
)
async def test_answers_to_uploads_update_the_backend_status(
    monkeypatch: pytest.MonkeyPatch, status_code: int, expected: BackendStatus
) -> None:
    _mock_uploads(monkeypatch, [httpx.Response(status_code)])

    async with _uploader("https://api.example.com") as uploader:
        uploader.backend_status = BackendStatus.UNAVAILABLE  # after a long outage
        with contextlib.suppress(UploadError):
            await uploader.upload_vorgang(_vorgang(PAST))

        assert uploader.backend_status is expected


@pytest.mark.asyncio
async def test_a_failing_object_does_not_make_the_backend_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_uploads(monkeypatch, [httpx.Response(500)] * 3)

    async with _uploader("https://api.example.com") as uploader:
        with pytest.raises(UploadError):
            await uploader.upload_vorgang(_vorgang(PAST))

        assert uploader.backend_status is BackendStatus.AVAILABLE


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "error", "outcome", "attempts"),
    [
        (httpx.Response(400), UploadError, UploadOutcome.REJECTED, 1),
        (httpx.Response(401), UploadAuthError, UploadOutcome.UNAUTHORIZED, 1),
        (httpx.Response(409), UploadConflictError, UploadOutcome.CONFLICT, 1),
        (httpx.Response(429), UploadError, UploadOutcome.RATE_LIMITED, 3),
        (httpx.ConnectError("refused"), UploadError, UploadOutcome.UNAVAILABLE, 3),
    ],
)
async def test_failed_upload_raises_with_the_result(
    monkeypatch: pytest.MonkeyPatch,
    answer: Answer,
    error: type[UploadError],
    outcome: UploadOutcome,
    attempts: int,
) -> None:
    requests = _mock_uploads(monkeypatch, [answer] * attempts)
    vorgang = to_api_model(_vorgang(PAST))

    async with _uploader("https://api.example.com") as uploader:
        with pytest.raises(error) as exc_info:
            await uploader.upload_vorgang(vorgang)

    assert type(exc_info.value) is error
    assert exc_info.value.result.outcome is outcome
    assert exc_info.value.result.attempts == len(requests) == attempts
    assert exc_info.value.payload == vorgang.model_dump_json().encode()
    assert uploader.upload_stats == {("vorgang", outcome): 1}


@pytest.mark.asyncio
async def test_uploads_run_in_parallel_up_to_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    running = 0
    most = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal running, most
        if request.method == "GET":
            return _key_status()
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.01)
        running -= 1
        return httpx.Response(201)

    _mock_backend(monkeypatch, handler)
    async with _uploader("https://api.example.com") as uploader:
        uploader.enable_compression = False  # so that all uploads start together
        await asyncio.gather(
            *(uploader.upload_vorgang(_vorgang(PAST)) for _ in range(12))
        )

    assert most == uploader.max_concurrent_connections == 4
    assert uploader.upload_stats == {("vorgang", UploadOutcome.STORED): 12}


@pytest.mark.asyncio
async def test_upload_needs_an_open_uploader() -> None:
    uploader = _uploader("https://api.example.com")
    with pytest.raises(RuntimeError, match="not open"):
        await uploader.upload_vorgang(_vorgang(PAST))


@pytest.mark.asyncio
async def test_retry_stops_if_the_uploader_was_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = _mock_uploads(monkeypatch, [httpx.Response(503)])
    uploader = await _uploader("https://api.example.com").open()

    async def close_instead_of_waiting(_: float) -> None:
        await uploader.close()

    monkeypatch.setattr(uploader_module.asyncio, "sleep", close_instead_of_waiting)
    with pytest.raises(RuntimeError, match="not open"):
        await uploader.upload_vorgang(_vorgang(PAST))
    assert len(requests) == 1


def test_retry_delay_grows_up_to_a_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(helpers_module.random, "uniform", lambda _, high: high)

    delays = [helpers_module._retry_delay(attempt) for attempt in (1, 2, 3, 10)]

    assert delays == [2, 4, 8, 60]


class _FakeClock:
    """Replaces waiting: sleeping only moves the time forward."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = 1000.0
        self._sleep = asyncio.sleep
        monkeypatch.setattr(uploader_module.asyncio, "sleep", self.sleep)
        # Only in the uploader: the event loop needs the real time.
        clock = SimpleNamespace(monotonic=lambda: self.now)
        monkeypatch.setattr(uploader_module, "time", clock)

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await self._sleep(0)


class _Backend:
    """A backend that is down for some time."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.clock = _FakeClock(monkeypatch)
        self.down_until = 0.0
        self.key_rejected = False
        self.checks = 0
        self.uploads = 0
        _mock_backend(monkeypatch, self.answer)
        _no_retry_delay(monkeypatch)

    def fail_for(self, seconds: float) -> None:
        self.down_until = self.clock.now + seconds

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            self.checks += 1
        else:
            self.uploads += 1
        if self.clock.now < self.down_until:
            raise httpx.ConnectError("refused", request=request)
        if self.key_rejected:
            return httpx.Response(401)
        return _key_status() if request.method == "GET" else httpx.Response(201)


@pytest.mark.asyncio
async def test_uploads_wait_together_for_the_backend(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    backend = _Backend(monkeypatch)

    async with _uploader("https://api.example.com") as uploader:
        # Compressing in threads takes real time. On a slow machine, the outage on the
        # fake clock would be over before all uploads have been sent once.
        uploader.enable_compression = False
        backend.fail_for(100)
        backend.checks = 0
        with caplog.at_level(logging.INFO, logger=UPLOADER_LOGGER):
            results = await asyncio.gather(
                *(uploader.upload_vorgang(_vorgang(PAST)) for _ in range(4))
            )

    assert [result.attempts for result in results] == [2] * 4
    assert backend.uploads == 8
    # After 1, 3, 7, 15, 31, 61, 91 and 121 s, by one upload for all four.
    assert backend.checks == 9
    [recovery] = [r for r in caplog.records if "answers again" in r.message]
    assert recovery.message == "Backend answers again after 121 s"
    assert _extra(recovery) == {"outage_seconds": 121}


@pytest.mark.asyncio
async def test_request_time_does_not_include_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _FakeClock(monkeypatch)
    _no_retry_delay(monkeypatch)
    monkeypatch.setattr(helpers_module, "_MIN_RATE_LIMIT_PAUSE", 30)
    answers: list[Answer] = [
        httpx.Response(429),
        httpx.ReadTimeout("slow"),
        httpx.Response(201),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return _key_status()
        clock.now += 2  # how long each request takes, also the one that fails
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    _mock_backend(monkeypatch, handler)
    async with _uploader("https://api.example.com") as uploader:
        result = await uploader.upload_vorgang(_vorgang(PAST))

    assert result.attempts == 3
    assert result.request_seconds == 6
    assert result.duration_seconds == 36


@pytest.mark.asyncio
async def test_a_long_outage_is_waited_for_only_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _Backend(monkeypatch)

    async with _uploader("https://api.example.com") as uploader:
        backend.fail_for(1000)
        start = backend.clock.now
        for _ in range(3):
            with pytest.raises(UploadError) as exc_info:
                await uploader.upload_vorgang(_vorgang(PAST))
            assert exc_info.value.result.outcome is UploadOutcome.UNAVAILABLE
            assert exc_info.value.result.attempts == 1
        assert backend.clock.now - start == 300

        # Once it is back, the next outage gets its own waiting time.
        backend.clock.now += 1000
        await uploader.upload_vorgang(_vorgang(PAST))
        backend.fail_for(200)
        result = await uploader.upload_vorgang(_vorgang(PAST))
        assert result.attempts == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("reopen", [True, False])
async def test_a_successful_check_ends_the_outage(
    monkeypatch: pytest.MonkeyPatch, reopen: bool
) -> None:
    backend = _Backend(monkeypatch)
    uploader = await _uploader("https://api.example.com").open()
    backend.fail_for(1000)
    with pytest.raises(UploadError):
        await uploader.upload_vorgang(_vorgang(PAST))

    backend.clock.now += 1000
    if reopen:
        await uploader.close()
        await uploader.open()
    else:
        assert await uploader.check_backend_status()

    # A new outage, so it is waited for.
    backend.fail_for(10)
    result = await uploader.upload_vorgang(_vorgang(PAST))
    assert result.attempts == 2
    await uploader.close()


def test_can_be_reopened_in_another_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.01)
        return _key_status() if request.method == "GET" else httpx.Response(201)

    _mock_backend(monkeypatch, handler)
    uploader = _uploader("https://api.example.com")
    uploader.enable_compression = False  # so that all uploads start together

    async def upload_more_than_there_are_slots() -> None:
        async with uploader:
            await asyncio.gather(
                *(uploader.upload_vorgang(_vorgang(PAST)) for _ in range(8))
            )

    asyncio.run(upload_more_than_there_are_slots())
    asyncio.run(upload_more_than_there_are_slots())

    assert uploader.upload_stats == {("vorgang", UploadOutcome.STORED): 16}


@pytest.mark.asyncio
async def test_http_never_uses_a_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The proxy would receive the API key unencrypted."""
    received: dict[str, list[bytes]] = {"backend": [], "proxy": []}

    async def serve(name: str) -> asyncio.Server:
        async def answer(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            received[name].append(await reader.readuntil(b"\r\n\r\n"))
            body = _key_status().content
            head = f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n"
            writer.write(f"{head}Connection: close\r\n\r\n".encode() + body)
            await writer.drain()
            writer.close()

        return await asyncio.start_server(answer, "127.0.0.1", 0)

    async with await serve("backend") as backend, await serve("proxy") as proxy:
        for name in ("no_proxy", "NO_PROXY", "HTTP_PROXY"):
            monkeypatch.delenv(name, raising=False)
        proxy_port = proxy.sockets[0].getsockname()[1]
        monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{proxy_port}")

        backend_port = backend.sockets[0].getsockname()[1]
        async with _uploader(f"http://127.0.0.1:{backend_port}"):
            pass

    assert received["proxy"] == []
    assert len(received["backend"]) == 1


@pytest.mark.asyncio
async def test_key_rejected_after_an_outage_is_an_auth_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _Backend(monkeypatch)

    async with _uploader("https://api.example.com") as uploader:
        backend.fail_for(10)
        backend.key_rejected = True
        with pytest.raises(UploadAuthError) as exc_info:
            await uploader.upload_vorgang(_vorgang(PAST))

    assert exc_info.value.result.attempts == 2


@pytest.mark.asyncio
async def test_a_429_pauses_all_uploads(monkeypatch: pytest.MonkeyPatch) -> None:
    pause = 0.2
    times: list[float] = []
    loop = asyncio.get_running_loop()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return _key_status()
        times.append(loop.time())
        first = len(times) == 1
        await asyncio.sleep(0.02)
        return httpx.Response(429 if first else 201, headers={"Retry-After": "0"})

    _mock_backend(monkeypatch, handler)
    _no_retry_delay(monkeypatch)
    monkeypatch.setattr(helpers_module, "_MIN_RATE_LIMIT_PAUSE", pause)
    async with _uploader("https://api.example.com") as uploader:
        # Compressing in threads would spread the first requests.
        uploader.enable_compression = False
        results = await asyncio.gather(
            *(uploader.upload_vorgang(_vorgang(PAST)) for _ in range(8))
        )

    assert sorted(result.attempts for result in results) == [1] * 7 + [2]
    # Four were already running, the other four and the retry had to wait.
    assert len(times) == 9
    assert times[3] - times[0] < pause
    assert times[4] - times[0] >= pause


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [(None, 5), ("0", 5), ("20", 20), ("9999", 60), ("soon", 5)],
)
def test_rate_limit_pause(
    monkeypatch: pytest.MonkeyPatch, retry_after: str | None, expected: float
) -> None:
    monkeypatch.setattr(helpers_module, "_retry_delay", lambda _: 4)

    assert helpers_module._rate_limit_pause(2, retry_after) == expected
