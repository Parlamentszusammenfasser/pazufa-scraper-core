"""Tests for tools.run_secrets_scan.

The unit tests replace git and the detect-secrets hook. The integration tests run
the real hook in a temporary git repository and are skipped without git.
"""

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

import pytest

from tools import run_secrets_scan
from tools.run_secrets_scan import TrackedFilesError, main, tracked_files

# A line the Secret Keyword detector of detect-secrets reports.
LEAK = 'password = "hunter2-hunter2"\n'  # pragma: allowlist secret

needs_git = pytest.mark.skipif(
    shutil.which("git") is None, reason="git is not available"
)


def _completed(
    stdout: bytes = b"", returncode: int = 0, stderr: bytes = b""
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(["git"], returncode, stdout, stderr)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A directory with a baseline and two files, as `git ls-files` lists them."""
    (tmp_path / ".secrets.baseline").write_text('{"results": {}}')
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "b.py").write_text("y = 2\n")
    return tmp_path


# --- tracked_files ---------------------------------------------------------


def test_tracked_files_leaves_out_the_baseline_and_missing_files(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = b"a.py\0pkg/b.py\0.secrets.baseline\0deleted.py\0"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _completed(listing))

    assert tracked_files(repo) == ["a.py", "pkg/b.py"]


def test_tracked_files_asks_git_in_the_given_directory(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        calls.append(command)
        return _completed()

    monkeypatch.setattr(subprocess, "run", fake_run)

    tracked_files(repo)

    assert calls == [["git", "-C", str(repo), "ls-files", "-z"]]


def test_tracked_files_reports_a_git_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failure = _completed(returncode=128, stderr=b"fatal: not a git repository\n")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: failure)

    with pytest.raises(TrackedFilesError, match="not a git repository"):
        tracked_files(repo)


def test_tracked_files_reports_missing_git(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_git(*args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", no_git)

    with pytest.raises(TrackedFilesError, match="cannot run git"):
        tracked_files(repo)


# --- main, with a fake hook ------------------------------------------------


class FakeHook:
    """Stands in for detect-secrets-hook and records how it was called."""

    def __init__(self, code: int = 0, output: str = "") -> None:
        self.code = code
        self.output = output
        self.argv: Optional[list[str]] = None
        self.cwd: Optional[Path] = None
        self.baseline_text: Optional[str] = None

    def __call__(self, argv: list[str]) -> int:
        self.argv = argv
        self.cwd = Path.cwd()
        self.baseline_text = Path(argv[1]).read_text(encoding="utf-8")
        print(self.output, end="")
        return self.code


@pytest.fixture
def hook(monkeypatch: pytest.MonkeyPatch, repo: Path) -> FakeHook:
    fake = FakeHook()
    monkeypatch.setattr(run_secrets_scan, "hook_main", fake)
    monkeypatch.setattr(
        run_secrets_scan, "tracked_files", lambda root: ["a.py", "pkg/b.py"]
    )
    return fake


def test_main_runs_the_hook_on_the_tracked_files_in_the_repository(
    repo: Path, hook: FakeHook
) -> None:
    assert main([], root=repo) == 0

    assert hook.argv is not None
    assert hook.argv[0] == "--baseline"
    assert hook.argv[2:] == ["a.py", "pkg/b.py"]
    assert hook.cwd == repo.resolve()


def test_main_gives_the_hook_a_copy_of_the_baseline(repo: Path, hook: FakeHook) -> None:
    before = (repo / ".secrets.baseline").read_text()

    main([], root=repo)

    assert hook.argv is not None
    assert hook.argv[1] != str(repo / ".secrets.baseline")  # not the tracked file
    assert hook.baseline_text == before  # but with the same content
    assert not Path(hook.argv[1]).exists()  # and removed again


def test_main_restores_the_working_directory(repo: Path, hook: FakeHook) -> None:
    before = Path.cwd()

    main([], root=repo)

    assert Path.cwd() == before


def test_main_passes_extra_arguments_to_the_hook(repo: Path, hook: FakeHook) -> None:
    main(["--verbose"], root=repo)

    assert hook.argv is not None
    assert hook.argv[2:] == ["--verbose", "a.py", "pkg/b.py"]


def test_main_shows_what_the_hook_found(
    repo: Path, hook: FakeHook, capsys: pytest.CaptureFixture[str]
) -> None:
    hook.code = 1
    hook.output = "ERROR: Potential secrets about to be committed\n"

    assert main([], root=repo) == 1

    assert "Potential secrets" in capsys.readouterr().out


def test_main_explains_an_out_of_date_baseline_in_its_own_words(
    repo: Path, hook: FakeHook, capsys: pytest.CaptureFixture[str]
) -> None:
    hook.code = 3
    hook.output = "The baseline file was updated.\nPlease `git add .secrets.baseline`\n"

    assert main([], root=repo) == 3

    out = capsys.readouterr().out
    assert "make secrets-update" in out
    assert "git add" not in out  # the hook's advice does not fit: ours is untouched


def test_main_needs_the_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([], root=tmp_path) == 2

    assert ".secrets.baseline not found" in capsys.readouterr().out


def test_main_stops_when_the_files_cannot_be_listed(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(root: Path) -> list[str]:
        raise TrackedFilesError("fatal: not a git repository")

    monkeypatch.setattr(run_secrets_scan, "tracked_files", broken)

    assert main([], root=repo) == 2
    assert "not a git repository" in capsys.readouterr().out


def test_main_does_not_pass_on_an_empty_scan(
    repo: Path, hook: FakeHook, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_secrets_scan, "tracked_files", lambda root: [])

    assert main([], root=repo) == 2
    assert hook.argv is None  # the hook was never asked, it would pass


# --- the real hook in a temporary repository -------------------------------


def _git(root: Path, *args: str) -> None:
    command = ["git", "-C", str(root), *args]
    subprocess.run(command, check=True, capture_output=True)  # noqa: S603  # test repo


def _write_baseline(root: Path) -> bytes:
    """Create the baseline of the tracked files, as `make secrets-update` does."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "detect_secrets",
            "scan",
            "--exclude-files",
            r"^\.secrets\.baseline$",
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )
    (root / ".secrets.baseline").write_bytes(result.stdout)
    return result.stdout


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    (tmp_path / "clean.py").write_text("x = 1\n")
    _git(tmp_path, "add", "clean.py")
    _write_baseline(tmp_path)
    _git(tmp_path, "add", ".secrets.baseline")
    return tmp_path


@needs_git
def test_a_clean_repository_passes(git_repo: Path) -> None:
    assert main([], root=git_repo) == 0


@needs_git
def test_a_new_secret_fails_and_the_baseline_stays_as_it_is(
    git_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = (git_repo / ".secrets.baseline").read_bytes()
    (git_repo / "leak.py").write_text(LEAK)
    _git(git_repo, "add", "leak.py")

    assert main([], root=git_repo) == 1

    assert "leak.py:1" in capsys.readouterr().out
    # "detect-secrets scan --baseline" would have recorded the secret here.
    assert (git_repo / ".secrets.baseline").read_bytes() == baseline


@needs_git
def test_a_known_secret_passes(git_repo: Path) -> None:
    (git_repo / "known.py").write_text(LEAK)
    _git(git_repo, "add", "known.py")
    _write_baseline(git_repo)  # the secret is accepted into the baseline

    assert main([], root=git_repo) == 0


@needs_git
def test_a_removed_secret_reports_the_baseline_as_out_of_date(
    git_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (git_repo / "known.py").write_text(LEAK)
    _git(git_repo, "add", "known.py")
    baseline = _write_baseline(git_repo)
    (git_repo / "known.py").write_text("x = 2\n")  # the secret is gone

    assert main([], root=git_repo) == 3

    assert "make secrets-update" in capsys.readouterr().out
    assert (git_repo / ".secrets.baseline").read_bytes() == baseline


@needs_git
def test_a_tracked_file_that_was_deleted_is_ignored(git_repo: Path) -> None:
    (git_repo / "gone.py").write_text("z = 3\n")
    _git(git_repo, "add", "gone.py")
    (git_repo / "gone.py").unlink()

    assert main([], root=git_repo) == 0


@needs_git
def test_a_directory_that_is_no_repository_fails_clearly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(
        "GIT_CEILING_DIRECTORIES", str(tmp_path.parent)
    )  # no parent repo
    (tmp_path / ".secrets.baseline").write_text('{"results": {}}')

    assert main([], root=tmp_path) == 2

    assert "Cannot list the files tracked by git" in capsys.readouterr().out
