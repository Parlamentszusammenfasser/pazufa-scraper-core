"""Tests for tools.run_checks.

The runner tests start tiny ``python -c`` subprocesses of the current
interpreter; no project tool (ruff, mypy, pytest, pip-audit) is ever invoked.
"""

import asyncio
import io
import os
import re
import subprocess
import sys
from typing import Optional

import pytest

from tools import run_checks
from tools.run_checks import (
    HIDE_CURSOR,
    PY,
    PYTEST_ERRORS,
    PYTEST_WARNINGS,
    SHOW_CURSOR,
    STYLES,
    Progress,
    Result,
    Status,
    Step,
    animate,
    build_steps,
    child_environment,
    clear_board,
    cmd,
    extract_matches,
    find_groups,
    find_missing_modules,
    format_failures,
    format_summary,
    format_warnings,
    main,
    paint,
    py,
    redraw,
    render_board,
    run_all,
    run_step,
    run_with_board,
    select_steps,
    step,
    supports_unicode,
    tail_lines,
    use_board,
    use_color,
)

ANSI = re.compile(r"\033\[[0-9;]*m")


@pytest.fixture(autouse=True)
def legacy_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the results independent of the console that runs the tests."""
    monkeypatch.setattr("tools.run_checks._windows_console_has_vt", lambda: False)


@pytest.fixture(autouse=True)
def _no_color_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the color decision independent of the environment of the test run."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)


def _python(code: str) -> tuple[str, ...]:
    """Return a command that runs ``code`` with the current interpreter."""
    return (sys.executable, "-c", code)


def _result(
    name: str,
    status: Status = Status.PASSED,
    reason: Optional[str] = None,
    output: str = "",
    warnings: Optional[str] = None,
) -> Result:
    return Result(
        name=name,
        status=status,
        duration=1.0,
        output=output,
        reason=reason,
        warnings=warnings,
    )


# Excerpts of real pytest output, see extract_matches.
PYTEST_STARTUP_WARNING = (
    "/venv/site-packages/pytest_asyncio/plugin.py:306: PytestDeprecationWarning: "
    'The configuration option "asyncio_default_fixture_loop_scope" is unset.\n'
    "The event loop scope for asynchronous fixtures will default to the fixture "
    "scope.\n"
    "\n"
    "  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))\n"
)
PYTEST_SUMMARY_WARNING = (
    "=============================== warnings summary "
    "===============================\n"
    "tests/test_a.py::test_one\n"
    "tests/test_a.py::test_two\n"
    "  /venv/site-packages/_pytest/fixtures.py:1392: PytestRemovedIn10Warning: "
    "Class-scoped fixtures defined as instance methods are deprecated.\n"
    "    fixturefunc = resolve_fixture_function(fixturedef, request)\n"
    "\n"
    "-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html\n"
)
PYTEST_CLEAN_OUTPUT = (
    "============================= test session starts "
    "==============================\n"
    "collected 2 items\n"
    "\n"
    "tests/test_a.py::test_warning_names_are_not_warnings PASSED     [100%]\n"
    "\n"
    "2 passed in 0.10s\n"
)


# --- command helpers -------------------------------------------------------


def test_py_prefixes_the_interpreter() -> None:
    assert py("ruff check") == (PY, "-m", "ruff", "check")


def test_py_does_not_split_extra_arguments() -> None:
    assert py("pylic check", "--a b") == (PY, "-m", "pylic", "check", "--a b")


def test_cmd_splits_a_command_line() -> None:
    assert cmd("poetry check") == ("poetry", "check")


def test_step_collects_commands() -> None:
    built = step("x", ("a",), ("b", "c"), requires="a")
    assert built == Step("x", (("a",), ("b", "c")), "a")


# --- build_steps -----------------------------------------------------------


def test_build_steps_names_and_order() -> None:
    names = [s.name for s in build_steps("linux")]
    assert names == [
        "test",  # the slowest step first, so parallel runs start it right away
        "lint",
        "format-check",
        "typecheck",
        "secrets-scan",
        "security",
        "security-ci",
        "licenses",
        "poetry-check",
    ]


def test_every_step_runs_a_single_command() -> None:
    # A step stops at its first failing command, so a second command would stay
    # unrun, and unreported, after a failure. Independent checks are separate steps.
    multiple = {
        s.name: len(s.commands) for s in build_steps("linux") if len(s.commands) != 1
    }

    assert multiple == {}


def test_the_split_steps_cover_the_former_commands() -> None:
    commands = {s.name: s.commands[0] for s in build_steps("linux")}

    assert commands["lint"] == py("ruff check")
    assert commands["format-check"] == py("ruff format --check")
    assert commands["security"] == py("tools.run_pip_audit")
    assert commands["security-ci"][:4] == (PY, "-m", "tools.run_pip_audit", "-r")
    assert "--require-hashes" in commands["security-ci"]


@pytest.mark.parametrize(
    ("operating_system", "expected"),
    [("linux", False), ("darwin", True), ("windows", True)],
)
def test_license_flag_only_off_linux(operating_system: str, expected: bool) -> None:
    licenses = {s.name: s for s in build_steps(operating_system)}["licenses"]
    assert ("--allow-extra-safe-licenses" in licenses.commands[0]) is expected


def test_secrets_scan_runs_the_hook_wrapper_and_not_scan_baseline() -> None:
    # "detect-secrets scan --baseline" adds new secrets to the baseline and exits 0,
    # so it can never fail; tools.run_secrets_scan runs detect-secrets-hook.
    scan = {s.name: s for s in build_steps("linux")}["secrets-scan"]

    assert scan.commands == (py("tools.run_secrets_scan"),)


def test_only_poetry_check_requires_an_executable() -> None:
    required = {s.name: s.requires for s in build_steps("linux") if s.requires}
    assert required == {"poetry-check": "poetry"}


# --- select_steps ----------------------------------------------------------


def test_select_steps_without_names_returns_all() -> None:
    steps = build_steps("linux")
    assert select_steps(steps, []) == steps


def test_select_steps_keeps_the_defined_order() -> None:
    selected = select_steps(build_steps("linux"), ["typecheck", "test", "lint"])
    assert [s.name for s in selected] == ["test", "lint", "typecheck"]


def test_select_steps_rejects_unknown_names() -> None:
    with pytest.raises(ValueError, match="unknown step"):
        select_steps(build_steps("linux"), ["lint", "nonsense"])


# --- preflight -------------------------------------------------------------


def test_find_missing_modules_reports_only_selected_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(run_checks, "_is_importable", lambda module: module != "mypy")
    steps = build_steps("linux")

    assert find_missing_modules(steps) == ["mypy"]
    assert find_missing_modules(select_steps(steps, ["lint"])) == []


def test_find_missing_modules_ignores_non_module_commands() -> None:
    steps = (step("poetry-check", cmd("poetry check"), requires="poetry"),)
    assert find_missing_modules(steps) == []


# --- output ----------------------------------------------------------------


def test_format_summary_all_passed() -> None:
    text = format_summary([_result("lint"), _result("test")])
    lines = text.splitlines()

    assert lines[0].startswith(" ✓ lint")
    assert lines[-1] == "2 of 2 checks passed, 0 failed, 0 skipped"
    assert "Rerun" not in text


def test_format_summary_failed_and_skipped() -> None:
    text = format_summary(
        [
            _result("lint"),
            _result("typecheck", Status.FAILED, "exit code 1"),
            _result("poetry-check", Status.SKIPPED, "Required poetry not found."),
        ]
    )

    assert "✗ typecheck" in text
    assert "exit code 1" in text
    assert "○ poetry-check" in text
    assert "1 of 3 checks passed, 1 failed, 1 skipped" in text
    assert "Rerun failed: python -m tools.run_checks typecheck" in text


def test_format_summary_keeps_the_duration_column_aligned() -> None:
    lines = format_summary(
        [
            _result("a", Status.FAILED, "exit code 1"),
            _result("long-name"),
        ]
    ).splitlines()

    assert lines[0].index("1.0s") == lines[1].index("1.0s")


def test_format_summary_ascii_fallback() -> None:
    text = format_summary(
        [_result("a"), _result("b", Status.FAILED), _result("c", Status.SKIPPED)],
        unicode=False,
    )
    assert text.isascii()
    assert " OK " in text
    assert " FAIL " in text
    assert " SKIP " in text


def test_format_summary_handles_no_results() -> None:
    assert format_summary([]).splitlines()[-1] == (
        "0 of 0 checks passed, 0 failed, 0 skipped"
    )


def test_format_failures_only_shows_failed_steps_with_output() -> None:
    text = format_failures(
        [
            _result("lint", output="fine"),
            _result("typecheck", Status.FAILED, "exit code 1", "error: bad\n"),
            _result("test", Status.FAILED, "exit code 1", ""),
        ]
    )
    assert text == "===== typecheck (exit code 1) =====\nerror: bad"


def test_format_summary_marks_steps_with_warnings() -> None:
    text = format_summary([_result("lint"), _result("test", warnings="something")])

    assert "test" in text.splitlines()[1]
    assert "(warnings)" in text.splitlines()[1]
    assert "(warnings)" not in text.splitlines()[0]
    assert "2 of 2 checks passed, 0 failed, 0 skipped, 1 with warnings" in (
        text.splitlines()
    )


def test_format_summary_hints_how_to_show_the_warnings() -> None:
    text = format_summary(
        [_result("test", warnings="a"), _result("lint"), _result("x", warnings="b")]
    )

    assert "Warnings in: test x" in text
    assert "python -m tools.run_checks --show-warnings test x" in text


def test_format_summary_leaves_out_the_hint_when_the_warnings_are_shown() -> None:
    text = format_summary([_result("test", warnings="a")], warnings_shown=True)

    assert "(warnings)" in text  # the marker stays
    assert "Warnings in" not in text


def test_format_summary_has_no_warning_hint_without_warnings() -> None:
    assert "Warnings in" not in format_summary([_result("lint")])


def test_extract_matches_finds_startup_warnings() -> None:
    found = extract_matches(PYTEST_STARTUP_WARNING + "...\n", PYTEST_WARNINGS)

    assert found is not None
    assert found.startswith("/venv/site-packages/pytest_asyncio/plugin.py:306:")
    assert "asyncio_default_fixture_loop_scope" in found
    # The continuation line belongs to the warning, the source line does not.
    assert "default to the fixture scope" in found
    assert "warnings.warn(" not in found


def test_extract_matches_finds_the_summary_section() -> None:
    found = extract_matches(
        PYTEST_CLEAN_OUTPUT + PYTEST_SUMMARY_WARNING, PYTEST_WARNINGS
    )

    assert found is not None
    assert "tests/test_a.py::test_one" in found
    assert "PytestRemovedIn10Warning" in found
    assert "-- Docs:" not in found
    assert "warnings summary" not in found


def test_extract_matches_reports_both_kinds_without_duplicates() -> None:
    output = PYTEST_STARTUP_WARNING + PYTEST_SUMMARY_WARNING
    found = extract_matches(output, PYTEST_WARNINGS)

    assert found is not None
    assert found.count("asyncio_default_fixture_loop_scope") == 1
    assert found.count("PytestRemovedIn10Warning") == 1
    # In the summary the indented warning line is not reported a second time.
    assert found.index("asyncio_default") < found.index("PytestRemovedIn10Warning")


def test_extract_matches_ignores_clean_output() -> None:
    # A test name that contains the word "warning" is not a warning.
    assert extract_matches(PYTEST_CLEAN_OUTPUT, PYTEST_WARNINGS) is None


def test_extract_matches_without_patterns_finds_nothing() -> None:
    assert extract_matches(PYTEST_SUMMARY_WARNING, ()) is None


def test_only_the_test_step_looks_for_warnings() -> None:
    patterns = {s.name: s.warnings for s in build_steps("linux") if s.warnings}
    assert patterns == {"test": PYTEST_WARNINGS}


def test_paint_wraps_text_when_color_is_on() -> None:
    assert paint("x", "red", color=True) == "\033[31mx\033[0m"


def test_paint_leaves_text_alone_when_color_is_off() -> None:
    assert paint("x", "red", color=False) == "x"


@pytest.mark.parametrize(
    ("mode", "isatty", "environ", "windows", "expected"),
    [
        ("always", False, {}, False, True),
        ("always", True, {"NO_COLOR": "1"}, False, True),  # the option wins
        ("never", True, {"FORCE_COLOR": "1"}, False, False),
        ("auto", True, {}, False, True),
        ("auto", False, {}, False, False),  # redirected to a file or pipe
        ("auto", True, {"NO_COLOR": "1"}, False, False),
        ("auto", True, {"NO_COLOR": ""}, False, True),  # empty counts as unset
        ("auto", False, {"FORCE_COLOR": "1"}, False, True),
        ("auto", False, {"FORCE_COLOR": "0"}, False, False),
        ("auto", True, {"NO_COLOR": "1", "FORCE_COLOR": "1"}, False, False),
        ("auto", True, {"TERM": "dumb"}, False, False),
        ("auto", True, {"TERM": "dumb", "FORCE_COLOR": "1"}, False, True),
        ("auto", True, {}, True, False),  # legacy Windows console
        ("auto", True, {"WT_SESSION": "x"}, True, True),  # Windows Terminal
    ],
)
def test_use_color(
    mode: str,
    isatty: bool,
    environ: dict[str, str],
    windows: bool,
    expected: bool,
) -> None:
    assert use_color(mode, isatty=isatty, environ=environ, windows=windows) is expected


def _mixed_results() -> list[Result]:
    return [
        _result("lint"),
        _result("test", warnings="w"),
        _result("typecheck", Status.FAILED, "exit code 1"),
        _result("poetry-check", Status.SKIPPED, "Required poetry not found."),
    ]


def test_format_summary_colors_each_status() -> None:
    lines = format_summary(_mixed_results(), color=True).splitlines()

    assert lines[0].startswith(f" {STYLES['green']}✓")
    assert lines[1].startswith(f" {STYLES['yellow']}✓")
    assert paint("(warnings)", "yellow", color=True) in lines[1]
    assert lines[2].startswith(f" {STYLES['red']}✗")
    assert paint("exit code 1", "red", color=True) in lines[2]
    assert lines[3].startswith(f" {STYLES['dim']}○")


def test_format_summary_paints_the_step_name_like_the_marker() -> None:
    lines = format_summary(_mixed_results(), color=True).splitlines()

    # The name is padded to the widest name before it is painted.
    assert f" {paint('lint        ', 'green', color=True)}" in lines[0]
    assert f" {paint('test        ', 'yellow', color=True)}" in lines[1]
    assert f" {paint('typecheck   ', 'red', color=True)}" in lines[2]
    assert f" {paint('poetry-check', 'dim', color=True)}" in lines[3]


def test_format_summary_colors_the_totals_by_the_worst_result() -> None:
    def totals(results: list[Result]) -> str:
        return format_summary(results, color=True).splitlines()[len(results)]

    assert totals([_result("a")]).startswith(STYLES["green"])
    assert totals([_result("a", warnings="w")]).startswith(STYLES["yellow"])
    assert totals([_result("a", warnings="w"), _result("b", Status.FAILED)]).startswith(
        STYLES["red"]
    )


def test_format_summary_has_no_escape_codes_without_color() -> None:
    assert "\033" not in format_summary(_mixed_results())
    assert "\033" not in format_summary(_mixed_results(), color=False)


@pytest.mark.parametrize("unicode", [True, False])
def test_format_summary_color_does_not_change_the_text_or_alignment(
    unicode: bool,
) -> None:
    plain = format_summary(_mixed_results(), unicode=unicode)
    colored = format_summary(_mixed_results(), unicode=unicode, color=True)

    assert ANSI.sub("", colored) == plain


def test_format_failures_colors_the_headers() -> None:
    results = [_result("typecheck", Status.FAILED, "exit code 1", "error: bad\n")]

    colored = format_failures(results, color=True)

    assert colored.startswith(STYLES["red"] + "===== typecheck (exit code 1) =====")
    assert ANSI.sub("", colored) == format_failures(results)


def test_format_summary_paints_the_duration_like_the_marker() -> None:
    lines = format_summary(_mixed_results(), color=True).splitlines()
    duration = f"{1.0:6.1f}s"

    assert paint(duration, "green", color=True) in lines[0]
    assert paint(duration, "yellow", color=True) in lines[1]
    assert paint(duration, "red", color=True) in lines[2]
    assert paint(duration, "dim", color=True) in lines[3]


# --- live board ------------------------------------------------------------


def _board_progress() -> Progress:
    """Return a progress with one finished, one running and one waiting step."""
    progress = Progress(("lint", "test", "docs"))
    progress.started["lint"] = 9.0
    progress.started["test"] = 10.0
    progress.finished["lint"] = Result("lint", Status.PASSED, 1.0, "", None)
    return progress


def test_progress_records_start_and_finish() -> None:
    progress = Progress(("a",))
    progress.start("a")
    progress.finish(_result("a"))

    assert "a" in progress.started
    assert progress.finished["a"].name == "a"


def test_render_board_shows_finished_running_and_waiting_steps() -> None:
    lines = render_board(_board_progress(), now=12.5, frame=0)

    assert lines[0] == f" ✓ lint  {1.0:6.1f}s"
    assert lines[1] == f" ⠋ test  {2.5:6.1f}s"  # elapsed since it started
    assert lines[2] == " · docs  waiting"


def test_render_board_advances_the_spinner_and_wraps_around() -> None:
    progress = _board_progress()

    assert render_board(progress, 12.5, 1)[1].startswith(" ⠙")
    assert render_board(progress, 12.5, 10)[1] == render_board(progress, 12.5, 0)[1]


def test_render_board_ascii_fallback() -> None:
    lines = render_board(_board_progress(), 12.5, 0, unicode=False)

    assert all(line.isascii() for line in lines)
    assert lines[0].startswith(" OK   lint")
    assert lines[1].startswith(" |    test")
    assert lines[2].startswith(" -    docs")


def test_render_board_colors_by_state() -> None:
    lines = render_board(_board_progress(), 12.5, 0, color=True)

    assert lines[0].startswith(f" {STYLES['green']}✓")
    assert paint(f"{1.0:6.1f}s", "green", color=True) in lines[0]
    assert lines[1].startswith(f" {STYLES['cyan']}⠋")
    assert paint(f"{2.5:6.1f}s", "cyan", color=True) in lines[1]
    assert lines[2].startswith(f" {STYLES['dim']}·")


def test_render_board_color_does_not_change_the_text() -> None:
    plain = render_board(_board_progress(), 12.5, 3)
    colored = render_board(_board_progress(), 12.5, 3, color=True)

    assert [ANSI.sub("", line) for line in colored] == plain


def test_render_board_omits_the_notes_of_finished_steps() -> None:
    progress = Progress(("test",))
    progress.finished["test"] = _result(
        "test", Status.FAILED, "exit code 1", warnings="w"
    )

    (line,) = render_board(progress, 0.0, 0)

    assert "exit code 1" not in line
    assert "(warnings)" not in line


def test_render_board_handles_no_steps() -> None:
    assert render_board(Progress(()), 0.0, 0) == []


def test_redraw_replaces_the_previous_lines_in_place() -> None:
    assert redraw(["a", "b"], 0) == "\r\033[2Ka\n\r\033[2Kb\n"
    assert redraw(["a", "b"], 2) == "\033[2A\r\033[2Ka\n\r\033[2Kb\n"


def test_clear_board_erases_the_drawn_lines() -> None:
    assert clear_board(0) == ""
    assert clear_board(3) == "\033[3A\033[J"


_BOARD_DEFAULTS = {
    "verbose": False,
    "isatty": True,
    "environ": {},
    "windows": False,
    "steps": 7,
    "columns": 80,
    "lines": 24,
}


@pytest.mark.parametrize(
    ("mode", "overrides", "expected"),
    [
        ("auto", {}, True),
        ("auto", {"isatty": False}, False),
        ("auto", {"verbose": True}, False),
        ("auto", {"environ": {"CI": "true"}}, False),
        ("auto", {"environ": {"TERM": "dumb"}}, False),
        ("auto", {"environ": {"NO_COLOR": "1"}}, True),  # color is a separate matter
        ("auto", {"windows": True}, False),
        ("auto", {"windows": True, "environ": {"WT_SESSION": "x"}}, True),
        ("auto", {"lines": 8}, False),  # one line per step plus the prompt must fit
        ("auto", {"lines": 9}, True),
        ("auto", {"columns": 39}, False),
        ("auto", {"columns": 40}, True),
        ("always", {"isatty": False}, True),
        ("always", {"verbose": True}, False),  # the board would hide the output
        ("never", {}, False),
    ],
)
def test_use_board(mode: str, overrides: dict[str, object], expected: bool) -> None:
    kwargs = {**_BOARD_DEFAULTS, **overrides}
    assert use_board(mode, **kwargs) is expected  # type: ignore[arg-type]


def test_windows_console_with_vt_needs_no_environment_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("tools.run_checks._windows_console_has_vt", lambda: True)
    kwargs = {**_BOARD_DEFAULTS, "windows": True}

    assert use_board("auto", **kwargs) is True  # type: ignore[arg-type]
    assert use_color("auto", isatty=True, environ={}, windows=True) is True
    assert use_color("auto", isatty=False, environ={}, windows=True) is False


def test_format_warnings_shows_one_block_per_step() -> None:
    text = format_warnings(
        [
            _result("lint"),
            _result("test", warnings="first"),
            _result("security", warnings="second"),
        ]
    )
    assert text == (
        "===== test (warnings) =====\nfirst\n\n===== security (warnings) =====\nsecond"
    )


def test_format_warnings_is_empty_without_warnings() -> None:
    assert format_warnings([_result("lint")]) == ""


def test_format_warnings_colors_the_headers_yellow() -> None:
    text = format_warnings([_result("test", warnings="w")], color=True)

    assert text.startswith(STYLES["yellow"] + "===== test (warnings) =====")
    assert ANSI.sub("", text) == format_warnings([_result("test", warnings="w")])


# --- failure output --------------------------------------------------------


def _failed(output: str, errors: Optional[str] = None) -> Result:
    return Result(
        name="test",
        status=Status.FAILED,
        duration=1.0,
        output=output,
        reason="exit code 1",
        errors=errors,
    )


def test_format_failures_full_shows_the_whole_output() -> None:
    text = format_failures([_failed("line 1\nline 2\n", errors="line 2")], mode="full")

    assert text == "===== test (exit code 1) =====\nline 1\nline 2"


def test_format_failures_short_shows_the_relevant_part_and_a_footer() -> None:
    text = format_failures(
        [_failed("noise\nRELEVANT\n", errors="RELEVANT")], mode="short"
    )

    assert "noise" not in text
    assert text.startswith("===== test (exit code 1) =====\nRELEVANT")
    assert text.endswith("--errors full shows everything)")


def test_format_failures_short_falls_back_to_the_last_lines() -> None:
    output = "\n".join(f"line {number}" for number in range(100))

    text = format_failures([_failed(output)], mode="short")

    assert "... 70 earlier lines hidden" in text
    assert "line 69" not in text
    assert "line 70" in text
    assert "line 99" in text


def test_format_failures_none_shows_nothing() -> None:
    assert format_failures([_failed("output", errors="o")], mode="none") == ""


def test_format_failures_short_has_no_footer_without_blocks() -> None:
    assert format_failures([_result("lint")], mode="short") == ""


def test_format_failures_colors_the_short_footer() -> None:
    text = format_failures([_failed("o", errors="o")], mode="short", color=True)

    assert text.endswith(paint(ANSI.sub("", text).splitlines()[-1], "dim", color=True))


def test_format_failures_keeps_the_colors_of_the_tool_output() -> None:
    colored = "\x1b[31mE   boom\x1b[0m"

    text = format_failures([_failed(colored)], mode="full", color=True)

    assert colored in text


# --- finding the relevant parts --------------------------------------------

PYTEST_FAILED_OUTPUT = (
    "============================= test session starts "
    "==============================\n"
    "collected 2 items\n"
    "tests/test_a.py::test_ok PASSED                                    [ 50%]\n"
    "tests/test_a.py::test_bad FAILED                                   [100%]\n"
    "=================================== FAILURES "
    "===================================\n"
    "___________________________________ test_bad "
    "___________________________________\n"
    "\n"
    "    def test_bad():\n"
    ">       assert 1 == 2\n"
    "E       assert 1 == 2\n"
    "\n"
    "tests/test_a.py:7: AssertionError\n"
    "=============================== warnings summary "
    "===============================\n"
    "tests/test_a.py::test_ok\n"
    "  /x/test_a.py:4: UserWarning: careful\n"
    '    warnings.warn("careful", UserWarning)\n'
    "\n"
    "-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html\n"
    "================================ tests coverage "
    "================================\n"
    "TOTAL    7    0   100%\n"
    "=========================== short test summary info "
    "============================\n"
    "FAILED tests/test_a.py::test_bad - assert 1 == 2\n"
    "==================== 1 failed, 1 passed, 1 warning in 0.05s "
    "====================\n"
)
# The same output as pytest prints it with FORCE_COLOR=1: codes in the middle of
# the lines that the patterns have to match.
PYTEST_COLORED_OUTPUT = (
    PYTEST_FAILED_OUTPUT.replace(
        "=============================== warnings summary "
        "===============================",
        "\x1b[33m=============================== warnings summary "
        "===============================\x1b[0m",
    )
    .replace(
        "___________________________________ test_bad "
        "___________________________________",
        "\x1b[31m\x1b[1m___________________________________ test_bad "
        "___________________________________\x1b[0m",
    )
    .replace("E       assert 1 == 2", "\x1b[1m\x1b[31mE       assert 1 == 2\x1b[0m")
    .replace("FAILED tests/", "\x1b[31mFAILED\x1b[0m tests/")
    .replace(
        "==================== 1 failed, 1 passed, 1 warning in 0.05s "
        "====================",
        "\x1b[31m==================== \x1b[31m\x1b[1m1 failed\x1b[0m, "
        "\x1b[32m1 passed\x1b[0m, \x1b[33m1 warning\x1b[0m\x1b[31m in 0.05s\x1b[0m"
        "\x1b[31m ====================\x1b[0m",
    )
)


def test_find_groups_keeps_the_codes_around_the_found_text() -> None:
    text = "a \x1b[31mred\x1b[0m b"

    assert find_groups(re.compile(r"(red)"), text) == ["\x1b[31mred\x1b[0m"]


def test_find_groups_matches_across_codes_in_the_middle() -> None:
    text = "\x1b[1mWARN\x1b[0m: x\nnext"

    assert find_groups(re.compile(r"^(WARN: x)$", re.MULTILINE), text) == [
        "\x1b[1mWARN\x1b[0m: x"
    ]


def test_find_groups_closes_a_color_that_is_left_open() -> None:
    (piece,) = find_groups(re.compile(r"(red)"), "\x1b[31mred")

    assert piece == "\x1b[31mred\x1b[0m"


def test_find_groups_drops_whitespace_around_the_found_text() -> None:
    assert find_groups(re.compile(r"(\s*x\s*)"), "  x  ") == ["x"]


def test_find_groups_skips_empty_matches() -> None:
    assert find_groups(re.compile(r"(\s*)$"), "   ") == []


def test_extract_matches_finds_the_failure_parts_of_pytest_output() -> None:
    found = extract_matches(PYTEST_FAILED_OUTPUT, PYTEST_ERRORS)

    assert found is not None
    assert found.startswith("=" * 35 + " FAILURES " + "=" * 35)
    assert "E       assert 1 == 2" in found
    assert "short test summary info" in found
    assert "FAILED tests/test_a.py::test_bad - assert 1 == 2" in found
    assert "1 failed, 1 passed, 1 warning in 0.05s" in found
    # Everything else is left out.
    assert "test session starts" not in found
    assert "PASSED" not in found
    assert "warnings summary" not in found
    assert "tests coverage" not in found


def test_extract_matches_finds_the_same_in_colored_output() -> None:
    plain = extract_matches(PYTEST_FAILED_OUTPUT, PYTEST_ERRORS)
    colored = extract_matches(PYTEST_COLORED_OUTPUT, PYTEST_ERRORS)

    assert colored is not None
    assert "\x1b[31m" in colored  # the colors are kept ...
    assert ANSI.sub("", colored) == plain  # ... around the same text


def test_extract_matches_finds_warnings_in_colored_output() -> None:
    plain = extract_matches(PYTEST_FAILED_OUTPUT, PYTEST_WARNINGS)
    colored = extract_matches(PYTEST_COLORED_OUTPUT, PYTEST_WARNINGS)

    assert plain is not None
    assert colored is not None
    assert ANSI.sub("", colored) == plain


def test_extract_matches_finds_a_failed_coverage_threshold() -> None:
    output = "TOTAL 7 0 100%\nFAIL Required test coverage of 85% not reached.\n"

    assert extract_matches(output, PYTEST_ERRORS) == (
        "FAIL Required test coverage of 85% not reached."
    )


def test_extract_matches_finds_failures_at_the_end_of_quiet_output() -> None:
    output = "=== FAILURES ===\nE   boom\n"

    assert extract_matches(output, PYTEST_ERRORS) == "=== FAILURES ===\nE   boom"


def test_extract_matches_finds_nothing_in_passed_output() -> None:
    assert extract_matches("1246 passed in 11.8s\n", PYTEST_ERRORS) is None


def test_only_the_test_step_has_error_patterns() -> None:
    patterns = {s.name: s.errors for s in build_steps("linux") if s.errors}
    assert patterns == {"test": PYTEST_ERRORS}


def test_tail_lines_keeps_short_text_as_it_is() -> None:
    assert tail_lines("a\nb\n", 5) == "a\nb"
    assert tail_lines("a\nb\n", 2) == "a\nb"


def test_tail_lines_cuts_the_beginning_and_says_so() -> None:
    assert tail_lines("a\nb\nc\nd\n", 2) == "... 2 earlier lines hidden\nc\nd"


# --- the environment of the step processes ---------------------------------


def test_child_environment_asks_the_tools_for_color() -> None:
    environ = {"PATH": "/bin", "NO_COLOR": "1"}

    env = child_environment(True, environ)

    assert env == {"PATH": "/bin", "FORCE_COLOR": "1"}
    assert environ == {"PATH": "/bin", "NO_COLOR": "1"}  # the input is not changed


def test_child_environment_switches_color_off() -> None:
    env = child_environment(False, {"PATH": "/bin", "FORCE_COLOR": "1"})

    assert env == {"PATH": "/bin", "NO_COLOR": "1"}


def test_supports_unicode_follows_the_stream_encoding() -> None:
    utf8 = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    ascii_stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    assert supports_unicode(utf8) is True
    assert supports_unicode(ascii_stream) is False


# --- running steps ---------------------------------------------------------


@pytest.mark.asyncio
async def test_run_step_passes_and_captures_output() -> None:
    result = await run_step(step("ok", _python("print('hello')")))

    assert result.status is Status.PASSED
    assert result.name == "ok"
    assert "hello" in result.output
    assert result.reason is None
    assert result.duration >= 0


@pytest.mark.asyncio
async def test_run_step_reports_a_failing_command() -> None:
    result = await run_step(step("bad", _python("print('boom'); raise SystemExit(3)")))

    assert result.status is Status.FAILED
    assert result.reason == "exit code 3"
    assert "boom" in result.output


@pytest.mark.asyncio
async def test_run_step_merges_stderr_into_the_output() -> None:
    code = "import sys; sys.stderr.write('oops'); raise SystemExit(1)"
    result = await run_step(step("bad", _python(code)))

    assert "oops" in result.output


@pytest.mark.asyncio
async def test_run_step_stops_at_the_first_failing_command() -> None:
    result = await run_step(
        step(
            "two",
            _python("raise SystemExit(1)"),
            _python("print('second ran')"),
        )
    )

    assert result.status is Status.FAILED
    assert "second ran" not in result.output


@pytest.mark.asyncio
async def test_run_step_runs_every_command_of_a_passing_step() -> None:
    result = await run_step(
        step("two", _python("print('first')"), _python("print('second')"))
    )

    assert result.status is Status.PASSED
    assert "first" in result.output
    assert "second" in result.output


@pytest.mark.asyncio
async def test_run_step_fails_when_the_executable_is_missing() -> None:
    result = await run_step(step("gone", ("definitely-not-a-real-tool-xyz",)))

    assert result.status is Status.FAILED
    assert result.reason is not None
    assert result.reason.startswith("Cannot start definitely-not-a-real-tool-xyz")


@pytest.mark.asyncio
async def test_run_step_skips_when_a_required_executable_is_missing() -> None:
    result = await run_step(
        step("skipme", _python("print('x')"), requires="definitely-not-a-real-tool-xyz")
    )

    assert result.status is Status.SKIPPED
    assert result.reason == "Required definitely-not-a-real-tool-xyz not found."
    assert result.output == ""


@pytest.mark.asyncio
async def test_run_step_verbose_streams_instead_of_capturing(
    capfd: pytest.CaptureFixture[str],
) -> None:
    result = await run_step(step("v", _python("print('streamed')")), verbose=True)

    assert result.status is Status.PASSED
    assert result.output == ""
    assert "streamed" in capfd.readouterr().out


@pytest.mark.asyncio
async def test_run_step_collects_warnings_of_a_passed_step() -> None:
    code = "print('UserWarning: careful\\n  detail')"
    result = await run_step(
        step("w", _python(code), warnings=(re.compile(r"^(\w+Warning: .*)", re.M),))
    )

    assert result.status is Status.PASSED
    assert result.warnings == "UserWarning: careful"


@pytest.mark.asyncio
async def test_run_step_does_not_collect_warnings_of_a_failed_step() -> None:
    code = "print('UserWarning: careful'); raise SystemExit(1)"
    result = await run_step(
        step("w", _python(code), warnings=(re.compile(r"^(\w+Warning: .*)", re.M),))
    )

    assert result.status is Status.FAILED
    assert result.warnings is None


@pytest.mark.asyncio
async def test_run_all_reports_progress() -> None:
    steps = [step("a", _python("print(1)")), step("b", _python("raise SystemExit(1)"))]
    progress = Progress(("a", "b"))

    results = await run_all(steps, jobs=1, verbose=False, progress=progress)

    assert set(progress.started) == {"a", "b"}
    assert progress.finished == {r.name: r for r in results}


@pytest.mark.asyncio
async def test_run_all_starts_a_queued_step_only_when_a_slot_is_free() -> None:
    steps = [
        step("slow", _python("import time; time.sleep(0.4)")),
        step("next", _python("print(1)")),
    ]
    progress = Progress(("slow", "next"))

    running = asyncio.create_task(
        run_all(steps, jobs=1, verbose=False, progress=progress)
    )
    await asyncio.sleep(0.15)
    assert "slow" in progress.started
    assert "next" not in progress.started  # still waiting for the only slot

    await running
    assert "next" in progress.finished


@pytest.mark.asyncio
async def test_animate_draws_in_place_and_cleans_up() -> None:
    stream = io.StringIO()
    task = asyncio.create_task(animate(Progress(("a", "b")), stream, interval=0.01))
    await asyncio.sleep(0.15)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    out = stream.getvalue()
    assert out.startswith(HIDE_CURSOR)
    assert "waiting" in out
    assert out.count("\033[2A") >= 2  # later frames overwrite the earlier ones
    assert out.endswith(clear_board(2) + SHOW_CURSOR)


@pytest.mark.asyncio
async def test_run_with_board_without_a_stream_prints_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    results = await run_with_board(
        [step("a", _python("print(1)"))], jobs=1, verbose=False
    )

    assert [r.status for r in results] == [Status.PASSED]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


@pytest.mark.asyncio
async def test_run_with_board_shows_and_then_erases_the_board() -> None:
    stream = io.StringIO()
    steps = [step("a", _python("print(1)")), step("b", _python("raise SystemExit(1)"))]

    results = await run_with_board(steps, jobs=2, verbose=False, board=stream)

    assert [r.status for r in results] == [Status.PASSED, Status.FAILED]
    out = stream.getvalue()
    assert out.startswith(HIDE_CURSOR)
    assert out.endswith(clear_board(2) + SHOW_CURSOR)


@pytest.mark.asyncio
async def test_run_with_board_restores_the_cursor_when_the_run_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(*args: object, **kwargs: object) -> list[Result]:
        await asyncio.sleep(0.05)  # let the animation start and hide the cursor
        raise RuntimeError("boom")

    monkeypatch.setattr(run_checks, "run_all", broken)
    stream = io.StringIO()

    with pytest.raises(RuntimeError, match="boom"):
        await run_with_board(
            [step("a", _python("print(1)"))], jobs=1, verbose=False, board=stream
        )

    out = stream.getvalue()
    assert out.startswith(HIDE_CURSOR)
    assert out.endswith(SHOW_CURSOR)


@pytest.mark.asyncio
async def test_run_step_finds_the_relevant_part_of_a_failed_step() -> None:
    pattern = re.compile(r"^(RELEVANT.*)$", re.MULTILINE)
    code = "print('noise'); print('RELEVANT part'); raise SystemExit(1)"

    result = await run_step(step("bad", _python(code), errors=(pattern,)))

    assert result.status is Status.FAILED
    assert result.errors == "RELEVANT part"
    assert "noise" in result.output  # the whole output is kept
    assert result.warnings is None


@pytest.mark.asyncio
async def test_run_step_has_no_error_part_for_a_passed_step() -> None:
    pattern = re.compile(r"^(RELEVANT.*)$", re.MULTILINE)

    result = await run_step(
        step("ok", _python("print('RELEVANT part')"), errors=(pattern,))
    )

    assert result.status is Status.PASSED
    assert result.errors is None


@pytest.mark.asyncio
async def test_run_step_passes_the_environment_to_the_processes() -> None:
    code = "import os; print(os.environ.get('RUN_CHECKS_TEST'))"

    result = await run_step(
        step("env", _python(code)), env={**os.environ, "RUN_CHECKS_TEST": "42"}
    )

    assert "42" in result.output


@pytest.mark.asyncio
async def test_run_with_board_makes_the_tools_follow_the_color_choice() -> None:
    code = "import os; print(os.environ.get('FORCE_COLOR'), os.environ.get('NO_COLOR'))"
    steps = [step("env", _python(code))]

    (colored,) = await run_with_board(steps, jobs=1, verbose=False, color=True)
    (plain,) = await run_with_board(steps, jobs=1, verbose=False, color=False)

    assert colored.output.strip() == "1 None"
    assert plain.output.strip() == "None 1"


@pytest.mark.asyncio
async def test_run_all_returns_results_in_step_order() -> None:
    slow = step("slow", _python("import time; time.sleep(0.3)"))
    fast = step("fast", _python("print('x')"))

    results = await run_all([slow, fast], jobs=2, verbose=False)

    assert [r.name for r in results] == ["slow", "fast"]


@pytest.mark.asyncio
async def test_run_all_continues_after_a_failure() -> None:
    bad = step("bad", _python("raise SystemExit(1)"))
    good = step("good", _python("print('x')"))

    results = await run_all([bad, good], jobs=1, verbose=False)

    assert [r.status for r in results] == [Status.FAILED, Status.PASSED]


# --- main ------------------------------------------------------------------


@pytest.fixture
def fake_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    steps = (
        step("ok", _python("print('fine')")),
        step("bad", _python("print('kaputt'); raise SystemExit(2)")),
    )
    monkeypatch.setattr(run_checks, "build_steps", lambda operating_system: steps)


@pytest.mark.usefixtures("fake_steps")
def test_main_returns_0_when_everything_passes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["ok"]) == 0
    assert "1 of 1 checks passed" in capsys.readouterr().out


@pytest.mark.usefixtures("fake_steps")
def test_main_returns_1_and_shows_failed_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == 1

    out = capsys.readouterr().out
    assert "===== bad (exit code 2) =====" in out
    assert "kaputt" in out
    assert "1 of 2 checks passed, 1 failed, 0 skipped" in out
    assert "Rerun failed: python -m tools.run_checks bad" in out


def test_main_only_marks_the_warnings_of_passed_steps(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = "print('UserWarning: careful')"
    steps = (
        step("w", _python(code), warnings=(re.compile(r"^(\w+Warning: .*)", re.M),)),
    )
    monkeypatch.setattr(run_checks, "build_steps", lambda operating_system: steps)

    assert main([]) == 0  # warnings do not fail the run

    out = capsys.readouterr().out
    assert "UserWarning: careful" not in out  # the text itself is not printed
    assert "=====" not in out
    assert "(warnings)" in out
    assert "1 with warnings" in out
    assert "Warnings in: w" in out
    assert "python -m tools.run_checks --show-warnings w" in out


def test_main_show_warnings_prints_the_warnings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = "print('UserWarning: careful')"
    steps = (
        step("w", _python(code), warnings=(re.compile(r"^(\w+Warning: .*)", re.M),)),
    )
    monkeypatch.setattr(run_checks, "build_steps", lambda operating_system: steps)

    assert main(["--show-warnings"]) == 0

    out = capsys.readouterr().out
    assert "===== w (warnings) =====\nUserWarning: careful" in out
    assert "(warnings)" in out  # the marker stays
    assert "Warnings in" not in out  # no hint, the warnings are shown


@pytest.mark.usefixtures("fake_steps")
def test_main_errors_full_is_the_default(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bad"]) == 1
    default = capsys.readouterr().out
    assert main(["bad", "--errors", "full"]) == 1
    explicit = capsys.readouterr().out

    for out in (default, explicit):
        assert "===== bad (exit code 2) =====\nkaputt" in out
        assert "--errors full shows everything" not in out  # no short-mode footer


@pytest.mark.usefixtures("fake_steps")
def test_main_errors_short_prints_the_relevant_part_and_a_footer(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["bad", "--errors", "short"]) == 1

    out = capsys.readouterr().out
    assert "kaputt" in out  # no error patterns, so the last lines
    assert "--errors full shows everything" in out


@pytest.mark.usefixtures("fake_steps")
def test_main_errors_none_prints_no_failure_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["bad", "--errors", "none"]) == 1  # the exit code does not change

    out = capsys.readouterr().out
    assert "kaputt" not in out
    assert "=====" not in out
    assert "1 failed" in out
    assert "Rerun failed: python -m tools.run_checks bad" in out


@pytest.mark.usefixtures("fake_steps")
def test_main_rejects_an_unknown_errors_mode() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--errors", "some"])
    assert raised.value.code == 2


@pytest.mark.usefixtures("fake_steps")
def test_main_colors_only_when_asked_to(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["ok"])  # captured output is not a terminal, so auto means no color
    assert "\033" not in capsys.readouterr().out

    main(["ok", "--color", "always"])
    assert "\033[32m" in capsys.readouterr().out

    main(["ok", "--color", "never"])
    assert "\033" not in capsys.readouterr().out

    monkeypatch.setenv("FORCE_COLOR", "1")
    main(["ok"])
    assert "\033[32m" in capsys.readouterr().out

    monkeypatch.setenv("NO_COLOR", "1")
    main(["ok"])
    assert "\033" not in capsys.readouterr().out


@pytest.mark.usefixtures("fake_steps")
def test_main_shows_the_board_on_stderr_only_when_asked_to(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["ok"])  # not a terminal, so auto shows no board
    captured = capsys.readouterr()
    assert HIDE_CURSOR not in captured.err

    main(["ok", "--progress", "always"])
    captured = capsys.readouterr()
    assert captured.err.startswith(HIDE_CURSOR)
    assert captured.err.endswith(SHOW_CURSOR)
    assert HIDE_CURSOR not in captured.out  # stdout keeps only the result
    assert "1 of 1 checks passed" in captured.out

    main(["ok", "--progress", "never"])
    assert HIDE_CURSOR not in capsys.readouterr().err


@pytest.mark.usefixtures("fake_steps")
def test_main_verbose_never_shows_the_board(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["-v", "ok", "--progress", "always"])

    assert HIDE_CURSOR not in capsys.readouterr().err


@pytest.mark.usefixtures("fake_steps")
def test_main_rejects_an_unknown_progress_mode() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--progress", "sparkle"])
    assert raised.value.code == 2


@pytest.mark.usefixtures("fake_steps")
def test_main_rejects_an_unknown_color_mode() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--color", "rainbow"])
    assert raised.value.code == 2


@pytest.mark.usefixtures("fake_steps")
def test_main_verbose_does_not_repeat_the_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["-v", "bad"]) == 1
    assert "=====" not in capsys.readouterr().out


@pytest.mark.usefixtures("fake_steps")
@pytest.mark.parametrize(
    "argv",
    [["nonsense"], ["--jobs", "0"], ["-v", "--jobs", "2"]],
)
def test_main_rejects_bad_arguments_with_exit_code_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(argv)
    assert raised.value.code == 2


@pytest.mark.usefixtures("fake_steps")
def test_main_help_lists_the_steps(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--help"])

    assert raised.value.code == 0
    out = capsys.readouterr().out
    assert "ok, bad" in out


@pytest.mark.usefixtures("fake_steps")
def test_main_returns_2_when_modules_are_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(run_checks, "find_missing_modules", lambda steps: ["ruff"])

    assert main([]) == 2
    err = capsys.readouterr().err
    assert "ruff" in err
    assert "poetry install --with dev" in err


def test_module_loads_without_rich() -> None:
    """A top-level import would crash before the hint about missing modules."""
    code = "import sys; sys.modules['rich'] = None; import tools.run_checks"
    completed = subprocess.run(  # noqa: S603  # code is a hardcoded test snippet
        [sys.executable, "-c", code],
        cwd=run_checks.REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr


@pytest.mark.usefixtures("fake_steps")
def test_main_returns_130_on_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupt(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(run_checks, "run_all", interrupt)

    assert main([]) == 130
    assert "Interrupted" in capsys.readouterr().err
