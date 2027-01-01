"""Tests for the release script's version and file bumps."""

from __future__ import annotations

import datetime
import importlib.util
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
_MODULE_PATH = REPO_ROOT / "tools" / "release.py"

_spec = importlib.util.spec_from_file_location("release", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
next_version = _module.next_version
bump_changelog = _module.bump_changelog
version_key = _module.version_key
trial_version = _module.trial_version


@pytest.mark.parametrize(
    ("current", "messages", "expected"),
    [
        ("0.3.5", ["fix: a", "docs: b"], "0.3.6"),
        ("0.3.5", ["feat(llm): a"], "0.3.6"),
        ("0.3.5", ["feat!: a"], "0.4.0"),
        ("0.3.5", ["fix: a\n\nBREAKING CHANGE: renamed X"], "0.4.0"),
        ("0.4.0rc1", ["fix: a"], "0.4.0"),
        ("1.2.3", ["fix: a"], "1.2.4"),
        ("1.2.3", ["fix: a", "feat: b"], "1.3.0"),
        ("1.2.3", ["refactor(cache)!: a"], "2.0.0"),
    ],
)
def test_next_version(current: str, messages: list[str], expected: str) -> None:
    assert next_version(current, messages) == expected


@pytest.mark.parametrize(("current", "messages"), [("0.3", ["fix: a"]), ("0.3.5", [])])
def test_next_version_refuses(current: str, messages: list[str]) -> None:
    with pytest.raises(ValueError):
        next_version(current, messages)


@pytest.mark.parametrize(
    ("lower", "higher"),
    [
        ("0.3.5rc1", "0.3.5"),
        ("0.3.5", "0.3.6rc1"),
        ("0.3.5rc2", "0.3.5rc10"),
        ("0.9.9", "0.10.0"),
    ],
)
def test_version_key_orders_rc_below_final(lower: str, higher: str) -> None:
    assert version_key(lower) < version_key(higher)


def test_version_key_refuses_other_forms() -> None:
    with pytest.raises(ValueError):
        version_key("v1.0")


def _run(cwd: Path, *command: str) -> str:
    return subprocess.run(  # noqa: S603  # fixed commands
        command, cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def release_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A git repo with a locked project without dependencies, so uv stays offline."""
    if shutil.which("uv") is None or shutil.which("git") is None:
        pytest.skip("needs uv and git")
    # Not the developer's settings: signed commits would wait for an approval.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("RELEASE_TARGET", raising=False)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_PYTHON", sys.executable)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.3.5"\nrequires-python = ">=3.12"\n',
        encoding="utf-8",
    )
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n### Fixed\n- a bug\n", encoding="utf-8"
    )
    _run(tmp_path, "uv", "lock")
    _run(tmp_path, "git", "init", "--quiet")
    _run(tmp_path, "git", "add", ".")
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    _run(tmp_path, "git", *identity, "commit", "--quiet", "--message", "fix: a")

    monkeypatch.setattr(_module, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(_module, "PYPROJECT", tmp_path / "pyproject.toml")
    monkeypatch.setattr(_module, "CHANGELOG", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(_module, "UV_LOCK", tmp_path / "uv.lock")
    return tmp_path


@pytest.mark.parametrize(
    ("version", "changed"),
    [
        ("0.4.0rc1", ["pyproject.toml", "uv.lock"]),
        ("0.4.0", ["CHANGELOG.md", "pyproject.toml", "uv.lock"]),
    ],
)
def test_main_commits_and_tags_a_matching_lockfile(
    release_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
    changed: list[str],
) -> None:
    monkeypatch.setenv("RELEASE_VERSION", version)

    _module.main()

    pyproject = tomllib.loads((release_repo / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["version"] == version
    _run(release_repo, "uv", "lock", "--check")  # raises if uv.lock is outdated
    committed = _run(release_repo, "git", "show", "--name-only", "--format=", "HEAD")
    assert committed.split() == changed
    assert _run(release_repo, "git", "status", "--porcelain") == ""
    assert _run(release_repo, "git", "tag", "--points-at", "HEAD").strip() == (
        f"v{version}"
    )


def test_main_refusal_changes_nothing(
    release_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RELEASE_VERSION", "0.3.4")

    with pytest.raises(SystemExit, match="not above"):
        _module.main()

    assert _run(release_repo, "git", "status", "--porcelain") == ""
    assert _run(release_repo, "git", "tag") == ""


@pytest.mark.parametrize(
    ("current", "expected"),
    [("0.3.5", "0.3.6.dev12"), ("0.4.0rc1", "0.4.0.dev12")],
)
def test_trial_version(current: str, expected: str) -> None:
    assert trial_version(current, "", "12") == expected


@pytest.mark.parametrize(("requested", "number"), [("0.4.0", "12"), ("", "")])
def test_trial_version_refuses(requested: str, number: str) -> None:
    with pytest.raises(ValueError):
        trial_version("0.3.5", requested, number)


def test_main_trial_run_only_sets_the_version(
    release_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    head = _run(release_repo, "git", "rev-parse", "HEAD")
    monkeypatch.delenv("RELEASE_VERSION", raising=False)
    monkeypatch.setenv("RELEASE_TARGET", "testpypi")
    monkeypatch.setenv("CI_PIPELINE_NUMBER", "12")

    _module.main()

    pyproject = tomllib.loads((release_repo / "pyproject.toml").read_text("utf-8"))
    assert pyproject["project"]["version"] == "0.3.6.dev12"
    _run(release_repo, "uv", "lock", "--check")  # raises if uv.lock is outdated
    assert _run(release_repo, "git", "status", "--porcelain").splitlines() == [
        " M pyproject.toml",
        " M uv.lock",
    ]
    assert _run(release_repo, "git", "rev-parse", "HEAD") == head
    assert _run(release_repo, "git", "tag") == ""


def test_main_refuses_an_unknown_target(
    release_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RELEASE_VERSION", "0.4.0")
    monkeypatch.setenv("RELEASE_TARGET", "testpipy")

    with pytest.raises(SystemExit, match="testpipy"):
        _module.main()

    assert _run(release_repo, "git", "status", "--porcelain") == ""
    assert _run(release_repo, "git", "tag") == ""


def test_bump_changelog_moves_unreleased_entries() -> None:
    text = "# Changelog\n\n## [Unreleased]\n### Fixed\n- a bug\n\n## [0.3.5] - 19.11.2026\n- old\n"
    assert bump_changelog(text, "0.3.6", datetime.date(2026, 11, 21)) == (
        "# Changelog\n\n## [Unreleased]\n\n## [0.3.6] - 21.11.2026\n### Fixed\n- a bug\n\n"
        "## [0.3.5] - 19.11.2026\n- old\n"
    )


@pytest.mark.parametrize(
    "text",
    [
        "# Changelog\n\n## [Unreleased]\n\n## [0.3.5] - 19.11.2026\n- old\n",
        "# Changelog\n",
    ],
)
def test_bump_changelog_refuses_empty_or_missing_unreleased(text: str) -> None:
    with pytest.raises(ValueError):
        bump_changelog(text, "0.3.6", datetime.date(2026, 11, 21))
