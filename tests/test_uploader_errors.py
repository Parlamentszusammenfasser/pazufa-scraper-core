"""Tests for classifying backend responses and the resulting exceptions."""

import pytest

from pazufa_corelib.uploader import (
    BackendStatus,
    BackendUnavailableError,
    UploadAuthError,
    UploadConflictError,
    UploadError,
    UploadOutcome,
    UploadResult,
    classify_response,
    error_from_result,
)

UNIQUE_VIOLATION = (
    "Database error: SQLX Database Operation Failed: error returned from database: "
    'duplicate key value violates unique constraint "sitzung_api_id_key"'
)


def _result(
    outcome: UploadOutcome, status_code: int | None = 400, *, compressed: bool = True
) -> UploadResult:
    return UploadResult(
        endpoint="vorgang",
        outcome=outcome,
        status_code=status_code,
        error_type="ConnectTimeout" if status_code is None else None,
        attempts=3,
        duration_seconds=1.5,
        request_seconds=0.5,
        payload_bytes=2000,
        sent_bytes=500 if compressed else 2000,
        compressed=compressed,
    )


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        (201, UploadOutcome.STORED),
        (304, UploadOutcome.UNCHANGED),
        (400, UploadOutcome.REJECTED),
        (401, UploadOutcome.UNAUTHORIZED),
        (403, UploadOutcome.UNAUTHORIZED),
        (404, UploadOutcome.REJECTED),
        (405, UploadOutcome.REJECTED),
        (408, UploadOutcome.UNAVAILABLE),
        (409, UploadOutcome.CONFLICT),
        (413, UploadOutcome.REJECTED),
        (415, UploadOutcome.REJECTED),
        (422, UploadOutcome.REJECTED),
        (429, UploadOutcome.RATE_LIMITED),
        (502, UploadOutcome.UNAVAILABLE),
        (503, UploadOutcome.UNAVAILABLE),
        (504, UploadOutcome.UNAVAILABLE),
    ],
)
def test_classifies_status(status_code: int, expected: UploadOutcome) -> None:
    assert classify_response(status_code) is expected


@pytest.mark.parametrize("status_code", [200, 204, 302])
def test_unexpected_success_or_redirect_is_not_stored(status_code: int) -> None:
    """E.g. a website answering 200 because the base URL is wrong."""
    assert classify_response(status_code, "<html>") is UploadOutcome.REJECTED


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "Validation error: Duplicate API ID of a station: 7f3c",
            UploadOutcome.REJECTED,
        ),
        (UNIQUE_VIOLATION, UploadOutcome.CONFLICT),
        (
            "Database error: SQLX Database Operation Failed: pool timed out while "
            "waiting for an open connection",
            UploadOutcome.UNAVAILABLE,
        ),
        ("Infrastructure error: Server error", UploadOutcome.UNAVAILABLE),
        ("", UploadOutcome.UNAVAILABLE),
    ],
)
def test_classifies_internal_error_by_text(body: str, expected: UploadOutcome) -> None:
    assert classify_response(500, body) is expected


def test_text_only_matters_for_500() -> None:
    """A proxy error page that quotes such a text stays temporary."""
    assert classify_response(502, "Validation error:") is UploadOutcome.UNAVAILABLE


def test_only_temporary_outcomes_are_retryable() -> None:
    assert {o for o in UploadOutcome if o.retryable} == {
        UploadOutcome.RATE_LIMITED,
        UploadOutcome.UNAVAILABLE,
    }
    assert not any(o.success and o.retryable for o in UploadOutcome)


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (UploadOutcome.UNAUTHORIZED, UploadAuthError),
        (UploadOutcome.CONFLICT, UploadConflictError),
        (UploadOutcome.REJECTED, UploadError),
        (UploadOutcome.RATE_LIMITED, UploadError),
        (UploadOutcome.UNAVAILABLE, UploadError),
    ],
)
def test_error_class_matches_outcome(
    outcome: UploadOutcome, expected: type[UploadError]
) -> None:
    result = _result(outcome)
    error = error_from_result(result, payload=b"{}", response_body="reason")

    assert type(error) is expected
    assert error.result is result
    assert error.payload == b"{}"
    assert error.response_body == "reason"
    assert error.retryable is outcome.retryable


def test_error_message_names_endpoint_outcome_and_reason() -> None:
    error = error_from_result(
        _result(UploadOutcome.REJECTED, 422), payload=b"", response_body="bad field"
    )
    assert str(error) == (
        "Upload to vorgang failed: rejected (422) after 3 attempt(s), "
        "500 bytes sent compressed: bad field"
    )


def test_error_message_for_uncompressed_upload() -> None:
    result = _result(UploadOutcome.REJECTED, compressed=False)
    error = error_from_result(result, payload=b"")
    assert str(error).endswith("2000 bytes sent uncompressed")


def test_error_message_without_response() -> None:
    error = error_from_result(_result(UploadOutcome.UNAVAILABLE, None), payload=b"")
    assert "unavailable (no response)" in str(error)


def test_error_message_shortens_long_responses_but_keeps_the_body() -> None:
    body = "x" * 10_000
    error = error_from_result(
        _result(UploadOutcome.REJECTED), payload=b"", response_body=body
    )
    assert len(str(error)) < 1_000
    assert error.response_body == body


@pytest.mark.parametrize("outcome", [UploadOutcome.STORED, UploadOutcome.UNCHANGED])
def test_successful_result_is_no_error(outcome: UploadOutcome) -> None:
    with pytest.raises(ValueError, match="Not a failed upload"):
        error_from_result(_result(outcome, 201), payload=b"")


@pytest.mark.parametrize(
    "status", [BackendStatus.UNAVAILABLE, BackendStatus.UNAUTHORIZED]
)
def test_backend_unavailable_error_names_the_status(status: BackendStatus) -> None:
    error = BackendUnavailableError(status)

    assert error.status is status
    assert str(error) == f"The backend can't take uploads: {status.value}"
    assert not isinstance(error, UploadError)
