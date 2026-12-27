"""Run all project checks and print a summary.

Every step runs even if an earlier one fails. Normal mode captures the output
and prints the output of failed steps in full (--errors short shows only the
relevant part, --errors none nothing). Passed steps whose output contains
warnings (where a step knows how to find them) are marked in the summary; their
text is printed with --show-warnings. Verbose mode streams everything.

Usage::

    poetry run python -m tools.run_checks
    poetry run python -m tools.run_checks -v            # stream all output
    poetry run python -m tools.run_checks lint test     # only these steps
    poetry run python -m tools.run_checks -j 4          # run steps in parallel
    poetry run python -m tools.run_checks --color never # also: NO_COLOR, FORCE_COLOR
    poetry run python -m tools.run_checks --progress never  # no live board
    poetry run python -m tools.run_checks --errors short    # relevant part only
    poetry run python -m tools.run_checks --show-warnings   # print the warnings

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

# The relevant part of a failed pytest run for --errors short. The patterns run on
# the output without ANSI codes; the sections end at the next "=== header ===".
PYTEST_ERRORS: Final = (
    # The failures (or collection errors) with their tracebacks.
    re.compile(
        r"^(=+ (?:FAILURES|ERRORS) =+\n.*?)(?=^=+ |\Z)", re.MULTILINE | re.DOTALL
    ),
    # A failed coverage threshold.
    re.compile(r"^((?:FAIL|ERROR)\b.*[Cc]overage.*)$", re.MULTILINE),
    # The list of failed tests.
    re.compile(
        r"^(=+ short test summary info =+\n.*?)(?=^=+ |\Z)", re.MULTILINE | re.DOTALL
    ),
    # The closing line with the counts.
    re.compile(r"^(=+ .*\b\d+ (?:failed|errors?)\b.* =+)$", re.MULTILINE),
)
SHORT_ERROR_LINES: Final = 30  # --errors short falls back to the last lines
ANSI_CODE: Final = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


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
    errors: tuple[re.Pattern[str], ...] = ()  # patterns for the relevant failure part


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
    errors: Optional[str] = None  # the relevant part of the output of a failed step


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
    errors: tuple[re.Pattern[str], ...] = (),
) -> Step:
    """Build a Step from one or more commands."""
    return Step(name, commands, requires, warnings, errors)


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
        step(
            "test",
            py("pytest -v"),
            warnings=PYTEST_WARNINGS,
            errors=PYTEST_ERRORS,
        ),
        # Every step runs one command: a step stops at its first failing command, so
        # a second command would stay unrun and unreported after a failure.
        step("lint", py("ruff check")),
        step("format-check", py("ruff format --check")),
        step("typecheck", py("mypy pazufa_corelib")),
        # The wrapper runs detect-secrets-hook, which fails on new secrets;
        # "detect-secrets scan --baseline" would add them to the baseline and pass.
        step("secrets-scan", py("tools.run_secrets_scan")),
        step("security", py("tools.run_pip_audit")),
        # The hash-pinned tools of the CI pipeline, audited apart from the project.
        step(
            "security-ci",
            py(
                "tools.run_pip_audit -r tools/ci-requirements.txt "
                "--require-hashes --disable-pip"
            ),
        ),
        step("licenses", py("pylic check", *_license_flags(operating_system))),
        step("poetry-check", cmd("poetry check"), requires="poetry"),
    )


# Running the Steps
async def _execute_step(
    step: Step, verbose: bool, env: Optional[Mapping[str, str]] = None
) -> tuple[Status, str, Optional[str]]:
    """Execute a single step; ``env`` replaces the environment of its processes."""
    if step.requires is not None and not which(step.requires):
        return Status.SKIPPED, "", f"Required {step.requires} not found."

    outputs: list[str] = []
    for command in step.commands:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=REPO_ROOT,
                env=env,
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


def _without_ansi(text: str) -> tuple[str, list[int]]:
    """Return ``text`` without ANSI codes and, per remaining character, its index."""
    pieces: list[str] = []
    offsets: list[int] = []
    position = 0
    for code in ANSI_CODE.finditer(text):
        pieces.append(text[position : code.start()])
        offsets.extend(range(position, code.start()))
        position = code.end()
    pieces.append(text[position:])
    offsets.extend(range(position, len(text)))
    return "".join(pieces), offsets


def find_groups(pattern: re.Pattern[str], text: str) -> list[str]:
    """Return group 1 of every match of ``pattern``, ignoring ANSI codes.

    The tools color their output, even in the middle of the lines a pattern has to
    match. So the pattern runs on the text without codes, but the pieces it finds
    are cut from the original text and keep their colors. Whitespace around a
    piece is dropped.
    """
    plain, offsets = _without_ansi(text)
    pieces = []
    for match in pattern.finditer(plain):
        start, end = match.span(1)
        group = plain[start:end]
        start += len(group) - len(group.lstrip())
        end -= len(group) - len(group.rstrip())
        if start >= end:
            continue
        # From just after the previous visible character to the next one, so that
        # the codes opening and closing the piece come along.
        raw_start = offsets[start - 1] + 1 if start else 0
        raw_end = offsets[end] if end < len(offsets) else len(text)
        piece = text[raw_start:raw_end]
        codes = ANSI_CODE.findall(piece)
        if codes and codes[-1] not in (RESET, "\x1b[m"):  # a color is left open
            piece += RESET
        pieces.append(piece)
    return pieces


def extract_matches(output: str, patterns: Sequence[re.Pattern[str]]) -> Optional[str]:
    """Collect the text the patterns find in ``output``, without duplicates."""
    found = [piece for pattern in patterns for piece in find_groups(pattern, output)]
    return "\n\n".join(dict.fromkeys(found)) or None


def tail_lines(text: str, count: int) -> str:
    """Return the last ``count`` lines of ``text``, with a note on the hidden ones."""
    lines = text.rstrip().splitlines()
    if len(lines) <= count:
        return "\n".join(lines)
    return "\n".join(
        [f"... {len(lines) - count} earlier lines hidden", *lines[-count:]]
    )


def child_environment(color: bool, environ: Mapping[str, str]) -> dict[str, str]:
    """Return the environment of the step processes, matching the ``color`` choice.

    Their output is captured, so the tools would not color it on their own.
    FORCE_COLOR makes ruff, pytest and others do it; NO_COLOR switches it off, also
    when the caller exported FORCE_COLOR.
    """
    env = dict(environ)
    if color:
        env.pop("NO_COLOR", None)
        env["FORCE_COLOR"] = "1"
    else:
        env.pop("FORCE_COLOR", None)
        env["NO_COLOR"] = "1"
    return env


async def run_step(
    step: Step, verbose: bool = False, env: Optional[Mapping[str, str]] = None
) -> Result:
    """Runs a step and times it."""
    start = time.perf_counter()
    status, output, reason = await _execute_step(step, verbose, env)
    # A failed step prints its whole output anyway, so look for warnings in passed
    # steps only; for failed steps find the relevant part, for --errors short.
    warnings = (
        extract_matches(output, step.warnings) if status is Status.PASSED else None
    )
    errors = extract_matches(output, step.errors) if status is Status.FAILED else None

    return Result(
        name=step.name,
        status=status,
        duration=time.perf_counter() - start,
        output=output,
        reason=reason,
        warnings=warnings,
        errors=errors,
    )


async def run_all(
    steps: Sequence[Step],
    *,
    jobs: int,
    verbose: bool,
    progress: Optional[Progress] = None,
    env: Optional[Mapping[str, str]] = None,
) -> list[Result]:
    """Run all steps, at most ``jobs`` at a time, and return results in step order.

    ``progress``, if given, is told when each step starts and finishes. ``env``
    replaces the environment of the step processes.
    """
    semaphore = asyncio.Semaphore(jobs)

    async def limited(step: Step) -> Result:
        async with semaphore:  # a step is "running" only once it holds a slot
            if progress is not None:
                progress.start(step.name)
            result = await run_step(step, verbose, env)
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
# Environment variables that tell a Windows terminal understands ANSI codes, for
# terminals that do not switch on the VT mode of the console (ANSICON).
WINDOWS_ANSI_HINTS: Final = ("WT_SESSION", "TERM", "TERM_PROGRAM", "ANSICON")


def paint(text: str, style: str, *, color: bool) -> str:
    """Wrap ``text`` in the ANSI codes of ``style`` if ``color`` is on.

    Pad the text before painting: the codes count as characters in format widths.
    """
    return f"{STYLES[style]}{text}{RESET}" if color else text


def _windows_console_has_vt() -> bool:
    """Ask Windows whether the console of stdout interprets ANSI codes."""
    # Imported here so that main() can report missing dev dependencies first.
    from rich.console import Console

    return not Console().legacy_windows


def _terminal_supports_ansi(
    isatty: bool, environ: Mapping[str, str], windows: bool
) -> bool:
    """Tell whether the output is a terminal that understands ANSI codes."""
    if not isatty or environ.get("TERM") == "dumb":
        return False
    if not windows or any(hint in environ for hint in WINDOWS_ANSI_HINTS):
        return True
    return _windows_console_has_vt()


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
    results: Sequence[Result],
    *,
    unicode: bool = True,
    color: bool = False,
    warnings_shown: bool = False,
) -> str:
    """Format the result rows, the totals and the hints.

    ``warnings_shown`` tells that the warnings are printed already, so the hint on
    how to show them is left out.
    """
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
    if warned and not warnings_shown:
        lines.append(
            f"Warnings in: {' '.join(warned)}"
            f"   (show with: python -m tools.run_checks --show-warnings "
            f"{' '.join(warned)})"
        )

    failed = [r.name for r in results if r.status is Status.FAILED]
    if failed:
        lines.append(
            f"Rerun failed: python -m tools.run_checks {' '.join(failed)}"
            "   (add -v for full output)"
        )

    return "\n".join(lines)


def format_failures(
    results: Sequence[Result], *, color: bool = False, mode: str = "full"
) -> str:
    """Return the captured output of the failed steps, one block per step.

    ``mode`` is the ``--errors`` option: "full" prints the whole output, "short"
    only the relevant part (what the step's error patterns find, else the last
    lines), and "none" nothing.
    """
    if mode == "none":
        return ""

    blocks = []
    for result in results:
        if result.status is not Status.FAILED:
            continue
        if mode == "full":
            text = result.output
        else:
            text = result.errors or tail_lines(result.output, SHORT_ERROR_LINES)
        if text.strip():
            header = paint(
                f"===== {result.name} ({result.reason}) =====", "red", color=color
            )
            blocks.append(f"{header}\n{text.rstrip()}")

    if mode == "short" and blocks:
        blocks.append(
            paint(
                "(--errors short shows the relevant part only; "
                "--errors full shows everything)",
                "dim",
                color=color,
            )
        )
    return "\n\n".join(blocks)


def format_warnings(results: Sequence[Result], *, color: bool = False) -> str:
    """Return the warnings found in passed steps, one block per step."""
    blocks = [
        f"{paint(f'===== {r.name} (warnings) =====', 'yellow', color=color)}\n"
        f"{r.warnings}"
        for r in results
        if r.warnings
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
    """Run the steps and, if a ``board`` stream is given, show their live progress.

    Unless the output is streamed (``verbose``), the step processes get an
    environment that makes their captured output follow the ``color`` choice.
    """
    env = None if verbose else child_environment(color, os.environ)
    if board is None:
        return await run_all(steps, jobs=jobs, verbose=verbose, env=env)

    progress = Progress(tuple(s.name for s in steps))
    animation = asyncio.create_task(
        animate(progress, board, unicode=unicode, color=color)
    )
    try:
        return await run_all(
            steps, jobs=jobs, verbose=verbose, progress=progress, env=env
        )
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
    parser.add_argument(
        "--errors",
        choices=("full", "short", "none"),
        default="full",
        help="output of failed steps: the whole output, only the relevant part, "
        "or none; ignored with -v (default: full)",
    )
    parser.add_argument(
        "--show-warnings",
        action="store_true",
        help="print the warnings of passed steps (default: only mark them); "
        "ignored with -v",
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

    warnings_shown = args.show_warnings and not args.verbose
    if not args.verbose:  # verbose mode has already streamed the output
        details = [format_failures(results, color=color, mode=args.errors)]
        if warnings_shown:
            details.append(format_warnings(results, color=color))
        for text in details:
            if text:
                print(text, end="\n\n")
    print(f"{len(results)} steps in {duration:.1f}s on {platform.system()}.")
    print(
        format_summary(
            results,
            unicode=supports_unicode(sys.stdout),
            color=color,
            warnings_shown=warnings_shown,
        )
    )

    return 1 if any(r.status is Status.FAILED for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
