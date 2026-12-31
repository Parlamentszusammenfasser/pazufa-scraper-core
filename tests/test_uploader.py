"""Tests for the Uploader, with a mocked backend."""

import asyncio
import logging
import traceback
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import AnyHttpUrl, SecretStr, ValidationError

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
    UploadOutcome,
    ValidationOutcome,
)
from pazufa_corelib.uploader.uploader import Uploader

UPLOADER_LOGGER = "pazufa_corelib.uploader.uploader"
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
    models, endpoint = upload.await_args.args
    assert endpoint == f"/api/v2/kalender/NW/{TERMIN:%Y-%m-%d}"
    assert [type(model) for model in models] == [Sitzung] * 3
    assert [model.nummer for model in models] == [7, 8, 8]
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

    result = await uploader.upload_Vorgang(vorgang)

    assert result is upload.return_value
    upload.assert_awaited_once()
    model, endpoint = upload.await_args.args
    assert type(model) is Vorgang
    assert endpoint == "/api/v2/vorgang"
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
        await uploader.upload_Vorgang(vorgang)

    upload.assert_not_called()
    expected = {("vorgang", outcome): 1} if outcome else {}
    assert uploader.validation_stats == expected
