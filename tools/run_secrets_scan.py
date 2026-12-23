"""Check the files tracked by git against ``.secrets.baseline``.

``detect-secrets scan --baseline`` is no check: it adds new findings to the
baseline and exits 0. ``detect-secrets-hook`` is the check, it exits 1 when it
finds a secret that is not in the baseline. But it scans only the files it is
given, so this wrapper passes it the files git tracks, as ``make secrets-scan``
and the ``secrets-scan`` step of ``tools.run_checks`` need.

The hook rewrites the baseline when a baselined finding moved or disappeared.
A check must not change a tracked file, so the hook works on a temporary copy
and this wrapper reports an out-of-date baseline instead.

Usage::

    poetry run python -m tools.run_secrets_scan

Extra arguments are passed through to the hook.

Exit codes: 0 no new secrets, 1 new secrets, 2 the scan could not run, 3 the
baseline is out of date (update it with ``make secrets-update``).
"""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Optional

from detect_secrets.pre_commit_hook import main as hook_main

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
BASELINE: Final = ".secrets.baseline"  # relative: that is how the baseline names files


class TrackedFilesError(Exception):
    """The files tracked by git could not be listed."""


def tracked_files(root: Path = REPO_ROOT) -> list[str]:
    """Return the scannable files git tracks in ``root``, relative to it.

    The baseline itself is left out, and so are tracked files that are missing on
    disk (deleted but not yet committed).

    Raises:
        TrackedFilesError: If git is missing or ``root`` is not a repository.
    """
    try:
        result = subprocess.run(  # noqa: S603  # fixed command, no user input
            ["git", "-C", str(root), "ls-files", "-z"],  # noqa: S607  # git from PATH
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise TrackedFilesError(f"cannot run git: {error}") from error
    if result.returncode != 0:
        message = result.stderr.decode(errors="replace").strip()
        raise TrackedFilesError(message or f"git ls-files exited {result.returncode}")

    names = (os.fsdecode(name) for name in result.stdout.split(b"\0") if name)
    return [n for n in names if n != BASELINE and (root / n).is_file()]


def main(argv: Optional[Sequence[str]] = None, *, root: Path = REPO_ROOT) -> int:
    """Run the hook on the tracked files of ``root`` and return the exit code."""
    extra = list(sys.argv[1:] if argv is None else argv)

    baseline = root / BASELINE
    if not baseline.is_file():
        print(f"{BASELINE} not found; create it with: make secrets-update")
        return 2
    try:
        files = tracked_files(root)
    except TrackedFilesError as error:
        print(f"Cannot list the files tracked by git: {error}")
        return 2
    if not files:  # the hook would pass without having scanned anything
        print("git lists no files to scan")
        return 2

    output = io.StringIO()
    with tempfile.TemporaryDirectory() as directory:
        working_copy = Path(directory) / "baseline.json"
        shutil.copyfile(baseline, working_copy)
        with contextlib.chdir(root), contextlib.redirect_stdout(output):
            code = hook_main(["--baseline", str(working_copy), *extra, *files])

    if code == 3:  # the hook asks to commit the baseline it rewrote; ours is intact
        print(
            "The baseline is out of date: a baselined finding moved or was removed.\n"
            "Update it with: make secrets-update"
        )
        return 3
    print(output.getvalue(), end="")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
