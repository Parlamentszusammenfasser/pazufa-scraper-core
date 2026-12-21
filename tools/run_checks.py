"""
Run run_checks for multiple checks of the current code.

Usage:: Usage::

    poetry run python -m tools.run_checks
    poetry run python -m tools.run_checks -v        for verbose
"""

import asyncio
import importlib.util
import shlex
import sys
import time
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path
from shutil import which
from typing import Final, Optional
import platform
from collections import Counter
from collections.abc import Sequence


# CONSTANTS

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
PY: Final = sys.executable
SECRETS_BASELINE: Final = REPO_ROOT / ".secrets.baseline"





# Data Models
@dataclass(frozen=True)
class Step:
    """
    Single Step of the checks.
    """

    name: str
    commands: tuple[tuple[str, ...], ...]
    requires: Optional[str] = None


class Status(StrEnum):
    PASSED = auto()
    FAILED = auto()
    SKIPPED = auto()


@dataclass(frozen=True)
class Result:
    name: str
    status: Status
    duration: float
    output: str
    reason: Optional[str] = None


def cmd(command: str) -> tuple[str, ...]:
    """Split a command line into an argument tuple."""
    return tuple(shlex.split(command))


def py(command: str, *extra: str) -> tuple[str, ...]:
    """Run a Python module with the interpreter of this runner.

    The interpreter path is kept out of ``shlex.split`` because on Windows it
    contains backslashes and often spaces. ``extra`` arguments are not split.
    """
    return (PY, "-m", *shlex.split(command), *extra)


def step(name: str, *commands: tuple[str, ...], requires: Optional[str] = None) -> Step:
    """Build a Step from one or more commands."""
    return Step(name, commands, requires)


def _license_flags(operating_system: str) -> tuple[str, ...]:
    """Return the extra pylic flags for the platform.

    cffi pulls in MIT-0 on Linux only, so elsewhere the safe license is unused.
    """
    if operating_system == "linux":
        return ()
    return ("--allow-extra-safe-licenses",)


def build_steps(operating_system: str) -> tuple[Step, ...]:
    """
    Builds the steps needed to run the checks.
    This is done in a function to allow for operatingsystem
    specific checks.


    Args:
        operating_system: Lowercase platform name, e.g. "linux" or "darwin".

    Returns:
        Tuple of Steps, in run order.

    """
    return (
        step("lint", py("ruff check"), py("ruff format --check")),
        step("typecheck", py("mypy pazufa_corelib")),
        step(
            "secrets-scan",
            py("detect_secrets scan --baseline", str(SECRETS_BASELINE)),
        ),
        step(
            "security",
            py("tools.run_pip_audit"),
            py(
                "tools.run_pip_audit -r tools/ci-requirements.txt "
                "--require-hashes --disable-pip"
            ),
        ),
        step("licenses", py("pylic check", *_license_flags(operating_system))),
        step("poetry-check", cmd("poetry check"), requires="poetry"),
        step("test", py("pytest -v")),
    )

# Running the Steps
async def _execute_step(step: Step, verbose: bool) -> tuple[Status, str, Optional[str]]:
    """Execute a single step."""
    if step.requires is not None and not which(step.requires):
        return Status.SKIPPED, "" , f"Required {step.requires} not found."

    outputs: list[str] = []
    for command in step.commands:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=REPO_ROOT,
                stdout= None if verbose else asyncio.subprocess.PIPE,
                stderr= None if verbose else asyncio.subprocess.STDOUT,
                )
        except FileNotFoundError:
            return Status.FAILED, "".join(outputs), f"Command {command[0]} not found."

        try:
            stdout, _ = await process.communicate()
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if stdout is not None:
                outputs.append(stdout.decode("utf-8", errors="replace"))
        if process.returncode != 0:
            return Status.FAILED, "".join(outputs), f"exit code {process.returncode}"
        return Status.PASSED, "".join(outputs), None


async def run_step(step:Step, verbose:bool=False) -> Result:
    """Runs a step and times it."""
    start = time.perf_counter()
    status, output, reason = await _execute_step(step, verbose)

    return (
        Result(
            name=step.name,
            status=status,
            duration=time.perf_counter() - start,
            output=output,
            reason=reason,

        )
    )

async def run_all(steps, *, jobs: int, verbose: bool) -> list[Result]:
    """
    Runs all Steps asynchronously.
    """
    semaphore = asyncio.Semaphore(jobs)

    async def limited(step: Step) -> Result:
        async with semaphore:
            return await run_step(step, verbose)

    return await asyncio.gather(*[limited(s) for s in steps])

# Preflight

def _module_of(command: tuple[str, ...]) -> Optional[str]:
    """Return the module started by a `python -m <module>` command, if it is one."""
    if len(command) > 2 and command[:2] == (PY, "-m"):
        return command[2]
    return None


def _is_importable(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


def find_missing_modules(steps: tuple[Step, ...]) -> list[str]:
    needed = {
        module
        for step in steps
        for command in step.commands
        if (module := _module_of(command)) is not None
    }
    return sorted(m for m in needed if not _is_importable(m))

### output

# (unicode marker, ascii marker) per status
MARKERS: Final = {
    Status.PASSED: ("✓", "OK"),
    Status.FAILED: ("✗", "FAIL"),
    Status.SKIPPED: ("○", "SKIP"),
}

def format_summary(results: Sequence[Result], *, unicode:bool = True) -> str:
    name_width = max((len(r.name) for r in results), default=0)
    marker_width = max(len(m[0 if unicode else 1]) for m in MARKERS.values())

    lines = []
    for result in results:
        marker = MARKERS[result.status][0 if unicode else 1]
        line = f" {marker:<{marker_width}} {result.name:<{name_width}}"
        if result.reason:
            line += f"  {result.reason}"
        line += f"  {result.duration:6.1f}s"
        lines.append(line)

    counts = Counter(r.status for r in results)
    lines.append(
        f"{counts[Status.PASSED]} of {len(results)} checks passed, "
        f"{counts[Status.FAILED]} failed, {counts[Status.SKIPPED]} skipped"
    )

    failed = [r.name for r in results if r.status is Status.FAILED]
    if failed:
        lines.append(f"Rerun failed: python -m tools.run_checks {' '.join(failed)}   (add -v for full output)")

    return "\n".join(lines)




### parser

def build_parser(steps):
    pass

### main

def main(argv: Optional[Sequence[str]] = None) -> int:
    start = time.perf_counter()

    steps = build_steps(platform.system().lower())
    parser = build_parser(steps)
    args = parser.parse_args(argv)

    missing_modules = find_missing_modules(steps)
    if missing_modules:
        ...
        return 2

    try:
        results = asyncio.run(run_all(steps, jobs=args.jobs, verbose=args.verbose))
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130

    duration = time.perf_counter() - start
    print(f"{len(results)} in {duration} seconds on {platform.system()}.")
    print(format_summary(results))

    return 1 if any(r.status == Status.PASSED for r in results) else 0



