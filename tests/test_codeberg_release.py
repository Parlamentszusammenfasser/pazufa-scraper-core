"""Tests for the script that creates the Codeberg release."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path

import pytest

from tools import codeberg_release

CHANGELOG = (
    "# Changelog\n\n## [Unreleased]\n- next\n\n"
    "## [0.4.0] - 01.02.2027\n### Fixed\n- a bug (#1)\n\n"
    "## [0.3.10] - 01.01.2027\n- ten\n\n## [0.3.1] - 01.12.2026\n- one\n"
)


class FakeCodeberg:
    """Stands in for urlopen: records the requests, answers with ``error``."""

    def __init__(self) -> None:
        self.requests: list[urllib.request.Request] = []
        self.error: urllib.error.URLError | None = None

    def __call__(self, request: urllib.request.Request, timeout: float) -> io.BytesIO:
        self.requests.append(request)
        if self.error:
            raise self.error
        return io.BytesIO(b"{}")


def _http_error(code: int, body: bytes = b"") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("url", code, "reason", Message(), io.BytesIO(body))


@pytest.fixture
def codeberg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeCodeberg:
    fake = FakeCodeberg()
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")
    monkeypatch.setattr(codeberg_release, "CHANGELOG", changelog)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setenv("CODEBERG_TOKEN", "test-token")
    monkeypatch.setattr("sys.argv", ["codeberg_release.py", "v0.4.0"])
    return fake


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("0.4.0", "### Fixed\n- a bug (#1)"),
        ("0.3.10", "- ten"),
        ("0.3.1", "- one"),  # the last section, and not 0.3.10
    ],
)
def test_changelog_section(version: str, expected: str) -> None:
    assert codeberg_release.changelog_section(CHANGELOG, version) == expected


@pytest.mark.parametrize(
    ("text", "match"),
    [
        (CHANGELOG, "no section"),
        ("## [9.9.9] - 01.01.2027\n\n## [0.4.0] - 01.02.2027\n- a\n", "empty"),
    ],
)
def test_changelog_section_refuses_missing_or_empty(text: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        codeberg_release.changelog_section(text, "9.9.9")


def test_main_creates_the_release(
    codeberg: FakeCodeberg, capsys: pytest.CaptureFixture[str]
) -> None:
    codeberg_release.main()

    (request,) = codeberg.requests
    assert request.get_method() == "POST"
    assert request.full_url == codeberg_release.RELEASES_URL
    assert request.get_header("Authorization") == "token test-token"
    assert request.get_header("User-agent") == "pazufa-release"
    assert isinstance(request.data, bytes)
    assert json.loads(request.data) == {
        "tag_name": "v0.4.0",
        "name": "v0.4.0",
        "body": "### Fixed\n- a bug (#1)",
    }
    assert capsys.readouterr().out == "Created release v0.4.0\n"


def test_main_accepts_an_existing_release(
    codeberg: FakeCodeberg, capsys: pytest.CaptureFixture[str]
) -> None:
    codeberg.error = _http_error(409)

    codeberg_release.main()

    assert capsys.readouterr().out == "Release v0.4.0 already exists\n"


@pytest.mark.parametrize(
    ("error", "match"),
    [
        (_http_error(403, b"token lacks scope"), "HTTP 403: token lacks scope"),
        (urllib.error.URLError("timed out"), "not reachable: timed out"),
    ],
)
def test_main_reports_a_failed_request(
    codeberg: FakeCodeberg, error: urllib.error.URLError, match: str
) -> None:
    codeberg.error = error

    with pytest.raises(SystemExit, match=match):
        codeberg_release.main()


def test_main_needs_a_token(
    codeberg: FakeCodeberg, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CODEBERG_TOKEN")

    with pytest.raises(SystemExit, match="CODEBERG_TOKEN"):
        codeberg_release.main()
    assert codeberg.requests == []


def test_main_needs_a_changelog_section(
    codeberg: FakeCodeberg, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["codeberg_release.py", "v9.9.9"])

    with pytest.raises(SystemExit, match=r"no section for 9\.9\.9"):
        codeberg_release.main()
    assert codeberg.requests == []
