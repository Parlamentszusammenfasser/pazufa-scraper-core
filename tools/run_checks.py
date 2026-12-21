"""Run all project checks and print a summary.

Every step runs even if an earlier one fails. Normal mode captures the output
and prints only the output of failed steps. Passed steps whose output contains
warnings (where a step knows how to find them) are marked in the summary;
verbose mode streams everything, warnings included.

Usage::

    poetry run python -m tools.run_checks
    poetry run python -m tools.run_checks -v            # stream all output
    poetry run python -m tools.run_checks lint test     # only these steps
    poetry run python -m tools.run_checks -j 4          # run steps in parallel
    poetry run python -m tools.run_checks --color never # also: NO_COLOR, FORCE_COLOR
    poetry run python -m tools.run_checks --progress never  # no live board

On a terminal the steps are shown as a live board on stderr while they run.

Exit codes: 0 all passed, 1 a step failed, 2 usage or environment error.
"""

import argparse
import asyncio
import importlib.util
import os
import platform
import re
import shlex
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum, auto
from pathlib import Path
from shutil import get_terminal_size, which
from typing import Final, Optional, TextIO

# CONSTANTS

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
PY: Final = sys.executable
SECRETS_BASELINE: Final = REPO_ROOT / ".secrets.baseline"

# pytest reports warnings in two places. The group of each pattern is the text
# to show; matches are shown in this order.
PYTEST_WARNINGS: Final = (
    # Raised outside of the tests (plugins, configuration, coverage). pytest does
    # not collect them in the summary; the line starts in column 0 and may be
    # followed by more lines up to the next blank line.
    re.compile(r"^((?!\s).*\w+Warning: .*(?:\n(?!\n).+)*)", re.MULTILINE),
    # The "warnings summary" section printed at the end of the run.
    re.compile(r"^=+ warnings summary =+\n(.*?)\n-- Docs:", re.MULTILINE | re.DOTALL),
)


# Data Models
@dataclass(frozen=True)
class Step:
    """
    Single Step of the checks.
    """

    name: str
    commands: tuple[tuple[str, ...], ...]
    requires: Optional[str] = None
    warnings: tuple[re.Pattern[str], ...] = ()  # patterns that find warnings in output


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
    warnings: Optional[str] = None  # warnings found in the output of a passed step


@dataclass
class Progress:
    """Live state of the steps, shared by the runner and the board."""

    names: tuple[str, ...]
    started: dict[str, float] = field(default_factory=dict)
    finished: dict[str, Result] = field(default_factory=dict)

    def start(self, name: str) -> None:
        """Record that a step began to run."""
        self.started[name] = time.perf_counter()

    def finish(self, result: Result) -> None:
        """Record the result of a finished step."""
        self.finished[result.name] = result


def cmd(command: str) -> tuple[str, ...]:
    """Split a command line into an argument tuple."""
    return tuple(shlex.split(command))


def py(command: str, *extra: str) -> tuple[str, ...]:
    """Run a Python module with the interpreter of this runner.

    The interpreter path is kept out of ``shlex.split`` because on Windows it
    contains backslashes and often spaces. ``extra`` arguments are not split.
    """
    return (PY, "-m", *shlex.split(command), *extra)


def step(
    name: str,
    *commands: tuple[str, ...],
    requires: Optional[str] = None,
    warnings: tuple[re.Pattern[str], ...] = (),
) -> Step:
    """Build a Step from one or more commands."""
    return Step(name, commands, requires, warnings)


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
        # The slowest step goes first, so it starts right away in parallel runs.
        step("test", py("pytest -v"), warnings=PYTEST_WARNINGS),
        step("lint", py("ruff check"), py("ruff format --check")),
        step("typecheck", py("mypy pazufa_corelib")),
        step(
            "secrets-scan",
            # Relative path: detect-secrets only skips the baseline file itself
            # when the name matches the scanned (relative) file names.
            py(
                "detect_secrets scan --baseline",
                str(SECRETS_BASELINE.relative_to(REPO_ROOT)),
            ),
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
    )


# Running the Steps
async def _execute_step(step: Step, verbose: bool) -> tuple[Status, str, Optional[str]]:
    """Execute a single step."""
    if step.requires is not None and not which(step.requires):
        return Status.SKIPPED, "", f"Required {step.requires} not found."

    outputs: list[str] = []
    for command in step.commands:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=REPO_ROOT,
                stdout=None if verbose else asyncio.subprocess.PIPE,
                stderr=None if verbose else asyncio.subprocess.STDOUT,
            )
        except OSError as error:  # FileNotFoundError, PermissionError, ...
            return (
                Status.FAILED,
                "".join(outputs),
                f"Cannot start {command[0]}: {error}",
            )

        try:
            stdout, _ = await process.communicate()
        finally:
            if process.returncode is None:  # cancelled, e.g. by Ctrl-C
                process.kill()
                await process.wait()
        if stdout is not None:
            outputs.append(stdout.decode("utf-8", errors="replace"))
        if process.returncode != 0:
            return Status.FAILED, "".join(outputs), f"exit code {process.returncode}"

    return Status.PASSED, "".join(outputs), None


def extract_warnings(output: str, patterns: Sequence[re.Pattern[str]]) -> Optional[str]:
    """Collect the text the patterns find in ``output``, without duplicates."""
    found = [m.group(1).strip() for p in patterns for m in p.finditer(output)]
    unique = list(dict.fromkeys(text for text in found if text))
    return "\n\n".join(unique) or None


async def run_step(step: Step, verbose: bool = False) -> Result:
    """Runs a step and times it."""
    start = time.perf_counter()
    status, output, reason = await _execute_step(step, verbose)
    # A failed step prints its whole output anyway, so look at passed steps only.
    warnings = (
        extract_warnings(output, step.warnings) if status is Status.PASSED else None
    )

    return Result(
        name=step.name,
        status=status,
        duration=time.perf_counter() - start,
        output=output,
        reason=reason,
        warnings=warnings,
    )


async def run_all(
    steps: Sequence[Step],
    *,
    jobs: int,
    verbose: bool,
    progress: Optional[Progress] = None,
) -> list[Result]:
    """Run all steps, at most ``jobs`` at a time, and return results in step order.

    ``progress``, if given, is told when each step starts and finishes.
    """
    semaphore = asyncio.Semaphore(jobs)

    async def limited(step: Step) -> Result:
        async with semaphore:  # a step is "running" only once it holds a slot
            if progress is not None:
                progress.start(step.name)
            result = await run_step(step, verbose)
            if progress is not None:
                progress.finish(result)
            return result

    return list(await asyncio.gather(*[limited(s) for s in steps]))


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


# Basic 16-color ANSI codes, so the terminal theme chooses the actual colors.
RESET: Final = "\033[0m"
STYLES: Final = {
    "green": "\033[32m",
    "yellow": "\033[33m",
    "red": "\033[31m",
    "cyan": "\033[36m",
    "dim": "\033[2m",
}
STATUS_STYLES: Final = {
    Status.PASSED: "green",
    Status.FAILED: "red",
    Status.SKIPPED: "dim",
}
# Environment variables that tell a Windows terminal understands ANSI codes.
WINDOWS_ANSI_HINTS: Final = ("WT_SESSION", "TERM", "TERM_PROGRAM", "ANSICON")


def paint(text: str, style: str, *, color: bool) -> str:
    """Wrap ``text`` in the ANSI codes of ``style`` if ``color`` is on.

    Pad the text before painting: the codes count as characters in format widths.
    """
    return f"{STYLES[style]}{text}{RESET}" if color else text


def _terminal_supports_ansi(
    isatty: bool, environ: Mapping[str, str], windows: bool
) -> bool:
    """Tell whether the output is a terminal that understands ANSI codes."""
    if not isatty or environ.get("TERM") == "dumb":
        return False
    return not windows or any(hint in environ for hint in WINDOWS_ANSI_HINTS)


def use_color(
    mode: str, *, isatty: bool, environ: Mapping[str, str], windows: bool = False
) -> bool:
    """Decide whether to color the output.

    ``mode`` is the ``--color`` option: "always" and "never" decide directly. For
    "auto" ``NO_COLOR`` (https://no-color.org) switches color off, ``FORCE_COLOR``
    switches it on, and otherwise it needs an interactive, capable terminal.
    """
    if mode == "always":
        return True
    if mode == "never":
        return False
    if environ.get("NO_COLOR"):
        return False
    if environ.get("FORCE_COLOR", "0") not in ("", "0"):
        return True
    return _terminal_supports_ansi(isatty, environ, windows)


def _marker_width(unicode: bool) -> int:
    return max(len(m[0 if unicode else 1]) for m in MARKERS.values())


def _format_row(
    result: Result,
    *,
    name_width: int,
    marker_width: int,
    unicode: bool,
    color: bool,
    notes: bool = True,
) -> str:
    """Format a finished step: marker, name and duration in the status color.

    With ``notes`` the reason and a warnings hint follow, after the duration so
    that the duration column stays aligned.
    """
    style = STATUS_STYLES[result.status]
    if result.warnings and result.status is Status.PASSED:
        style = "yellow"
    # Pad first, then paint: the ANSI codes count as characters in format widths.
    marker = f"{MARKERS[result.status][0 if unicode else 1]:<{marker_width}}"
    name = f"{result.name:<{name_width}}"
    duration = f"{result.duration:6.1f}s"
    line = (
        f" {paint(marker, style, color=color)} {paint(name, style, color=color)}"
        f"  {paint(duration, style, color=color)}"
    )
    if not notes:
        return line

    parts = []
    if result.reason:
        parts.append(paint(result.reason, STATUS_STYLES[result.status], color=color))
    if result.warnings:
        parts.append(paint("(warnings)", "yellow", color=color))
    if parts:
        line += f"  {' '.join(parts)}"
    return line


def format_summary(
    results: Sequence[Result], *, unicode: bool = True, color: bool = False
) -> str:
    name_width = max((len(r.name) for r in results), default=0)
    marker_width = _marker_width(unicode)

    lines = [
        _format_row(
            r,
            name_width=name_width,
            marker_width=marker_width,
            unicode=unicode,
            color=color,
        )
        for r in results
    ]

    counts = Counter(r.status for r in results)
    totals = (
        f"{counts[Status.PASSED]} of {len(results)} checks passed, "
        f"{counts[Status.FAILED]} failed, {counts[Status.SKIPPED]} skipped"
    )
    with_warnings = sum(1 for r in results if r.warnings)
    if with_warnings:
        totals += f", {with_warnings} with warnings"
    if counts[Status.FAILED]:
        totals = paint(totals, "red", color=color)
    elif with_warnings:
        totals = paint(totals, "yellow", color=color)
    elif results:
        totals = paint(totals, "green", color=color)
    lines.append(totals)

    warned = [r.name for r in results if r.warnings]
    if warned:
        lines.append(
            f"Warnings in: {' '.join(warned)}"
            f"   (show with: python -m tools.run_checks -v {' '.join(warned)})"
        )

    failed = [r.name for r in results if r.status is Status.FAILED]
    if failed:
        lines.append(
            f"Rerun failed: python -m tools.run_checks {' '.join(failed)}"
            "   (add -v for full output)"
        )

    return "\n".join(lines)


def format_failures(results: Sequence[Result], *, color: bool = False) -> str:
    """Return the captured output of the failed steps, one block per step."""
    blocks = [
        f"{paint(f'===== {r.name} ({r.reason}) =====', 'red', color=color)}\n"
        f"{r.output.rstrip()}"
        for r in results
        if r.status is Status.FAILED and r.output.strip()
    ]
    return "\n\n".join(blocks)


def supports_unicode(stream: TextIO) -> bool:
    """Tell whether the stream can encode the unicode status markers."""
    try:
        "✓✗○".encode(stream.encoding or "ascii")
    except UnicodeEncodeError:
        return False
    return True


### live board

SPINNER_FRAMES: Final = ("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏", "|/-\\")  # (unicode, ascii)
WAITING_MARKERS: Final = ("·", "-")  # (unicode, ascii)
HIDE_CURSOR: Final = "\033[?25l"
SHOW_CURSOR: Final = "\033[?25h"
BOARD_MIN_COLUMNS: Final = 40


def render_board(
    progress: Progress,
    now: float,
    frame: int,
    *,
    unicode: bool = True,
    color: bool = False,
) -> list[str]:
    """Return one line per step: waiting, running with its elapsed time, or done.

    Finished steps look like the rows of the final summary, without the notes.
    ``now`` is a ``time.perf_counter()`` value and ``frame`` picks the spinner
    frame, so the result depends on nothing but the arguments.
    """
    name_width = max((len(n) for n in progress.names), default=0)
    marker_width = _marker_width(unicode)
    spinner = SPINNER_FRAMES[0 if unicode else 1]

    lines = []
    for name in progress.names:
        if name in progress.finished:
            lines.append(
                _format_row(
                    progress.finished[name],
                    name_width=name_width,
                    marker_width=marker_width,
                    unicode=unicode,
                    color=color,
                    notes=False,
                )
            )
            continue
        if name in progress.started:
            style = "cyan"
            marker = spinner[frame % len(spinner)]
            text = f"{now - progress.started[name]:6.1f}s"
        else:
            style = "dim"
            marker = WAITING_MARKERS[0 if unicode else 1]
            text = f"{'waiting':>7}"
        marker = f"{marker:<{marker_width}}"
        lines.append(
            f" {paint(marker, style, color=color)}"
            f" {paint(f'{name:<{name_width}}', style, color=color)}"
            f"  {paint(text, style, color=color)}"
        )
    return lines


def redraw(lines: Sequence[str], previous: int) -> str:
    """Return the text that replaces the ``previous`` board lines with ``lines``."""
    up = f"\033[{previous}A" if previous else ""
    return up + "".join(f"\r\033[2K{line}\n" for line in lines)


def clear_board(previous: int) -> str:
    """Return the text that erases the ``previous`` board lines."""
    return f"\033[{previous}A\033[J" if previous else ""


async def animate(
    progress: Progress,
    stream: TextIO,
    *,
    unicode: bool = True,
    color: bool = False,
    interval: float = 0.1,
) -> None:
    """Redraw the board on ``stream`` until cancelled, then erase it.

    The cursor is hidden meanwhile and always shown again, also on Ctrl-C.
    """
    drawn = 0
    frame = 0
    stream.write(HIDE_CURSOR)
    try:
        while True:
            lines = render_board(
                progress, time.perf_counter(), frame, unicode=unicode, color=color
            )
            stream.write(redraw(lines, drawn))
            stream.flush()
            drawn = len(lines)
            frame += 1
            await asyncio.sleep(interval)
    finally:
        stream.write(clear_board(drawn) + SHOW_CURSOR)
        stream.flush()


def use_board(
    mode: str,
    *,
    verbose: bool,
    isatty: bool,
    environ: Mapping[str, str],
    windows: bool = False,
    steps: int,
    columns: int,
    lines: int,
) -> bool:
    """Decide whether to show the live board.

    Verbose mode streams the output of the steps to the terminal, which the board
    would overwrite, so it never shows the board. ``mode`` is ``--progress``:
    "always" and "never" decide directly. "auto" needs an interactive terminal
    outside of CI that is big enough for one line per step.
    """
    if verbose or mode == "never":
        return False
    if mode == "always":
        return True
    if environ.get("CI") or not _terminal_supports_ansi(isatty, environ, windows):
        return False
    return lines > steps + 1 and columns >= BOARD_MIN_COLUMNS


async def run_with_board(
    steps: Sequence[Step],
    *,
    jobs: int,
    verbose: bool,
    board: Optional[TextIO] = None,
    unicode: bool = True,
    color: bool = False,
) -> list[Result]:
    """Run the steps and, if a ``board`` stream is given, show their live progress."""
    if board is None:
        return await run_all(steps, jobs=jobs, verbose=verbose)

    progress = Progress(tuple(s.name for s in steps))
    animation = asyncio.create_task(
        animate(progress, board, unicode=unicode, color=color)
    )
    try:
        return await run_all(steps, jobs=jobs, verbose=verbose, progress=progress)
    finally:
        animation.cancel()
        await asyncio.gather(animation, return_exceptions=True)  # let it clean up


### parser


def build_parser(steps: Sequence[Step]) -> argparse.ArgumentParser:
    """Build the command line parser; the help text lists the step names."""
    names = ", ".join(s.name for s in steps)
    parser = argparse.ArgumentParser(
        prog="python -m tools.run_checks",
        description="Run all project checks and print a summary.",
    )
    parser.add_argument(
        "steps",
        nargs="*",
        metavar="STEP",
        help=f"steps to run, default all ({names})",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="stream the output of every step"
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=1,
        metavar="N",
        help="steps to run in parallel (default: 1)",
    )
    parser.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto",
        help="color the summary; auto honors NO_COLOR and FORCE_COLOR (default: auto)",
    )
    parser.add_argument(
        "--progress",
        choices=("auto", "always", "never"),
        default="auto",
        help="live board on stderr while the steps run; auto needs a terminal "
        "and is off in CI and with -v (default: auto)",
    )
    return parser


def select_steps(steps: Sequence[Step], names: Sequence[str]) -> tuple[Step, ...]:
    """Pick the named steps in their defined order; no names selects all.

    Raises:
        ValueError: If a name matches no step.
    """
    unknown = sorted(set(names) - {s.name for s in steps})
    if unknown:
        raise ValueError(f"unknown step(s): {', '.join(unknown)}")
    if not names:
        return tuple(steps)
    return tuple(s for s in steps if s.name in names)


### main


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the checks and return the exit code."""
    steps = build_steps(platform.system().lower())
    parser = build_parser(steps)
    args = parser.parse_args(argv)

    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    if args.verbose and args.jobs > 1:
        parser.error("--verbose cannot be combined with --jobs greater than 1")
    try:
        selected = select_steps(steps, args.steps)
    except ValueError as error:
        parser.error(str(error))

    missing_modules = find_missing_modules(selected)
    if missing_modules:
        print(
            f"Missing in {PY}: {', '.join(missing_modules)}\n"
            "Install the dev dependencies with: poetry install --with dev",
            file=sys.stderr,
        )
        return 2

    color = use_color(
        args.color,
        isatty=sys.stdout.isatty(),
        environ=os.environ,
        windows=os.name == "nt",
    )
    size = get_terminal_size()
    show_board = use_board(
        args.progress,
        verbose=args.verbose,
        isatty=sys.stderr.isatty(),
        environ=os.environ,
        windows=os.name == "nt",
        steps=len(selected),
        columns=size.columns,
        lines=size.lines,
    )

    start = time.perf_counter()
    try:
        results = asyncio.run(
            run_with_board(
                selected,
                jobs=args.jobs,
                verbose=args.verbose,
                board=sys.stderr if show_board else None,
                unicode=supports_unicode(sys.stderr),
                color=color,
            )
        )
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130
    duration = time.perf_counter() - start

    if not args.verbose:  # verbose mode has already streamed the output
        failures = format_failures(results, color=color)
        if failures:
            print(failures, end="\n\n")
    print(f"{len(results)} steps in {duration:.1f}s on {platform.system()}.")
    print(format_summary(results, unicode=supports_unicode(sys.stdout), color=color))

    return 1 if any(r.status is Status.FAILED for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
