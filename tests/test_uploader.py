"""Tests for the Uploader, with a mocked backend."""

import logging
import traceback
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import AnyHttpUrl, SecretStr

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
