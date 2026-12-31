"""Backend responses to uploads: what they mean, and the matching exceptions.

The backend has no machine-readable error codes. It reports some permanent data
errors as 500 and only the text tells them apart, so all knowledge about status
codes and message texts is kept in `classify_response`.
"""

from __future__ import annotations

from http import HTTPStatus

from .result import BackendStatus, UploadOutcome, UploadResult

_MAX_BODY_IN_MESSAGE = 500


class UploadError(RuntimeError):
    """The backend did not store the object.

    Problems found before sending raise `UploadValidationError` instead. If the last
    attempt got no response, ``__cause__`` is the httpx exception.

    Attributes:
        result: What happened, in the same form as for a successful upload.
        payload: The JSON that was sent, always uncompressed. Whether the request
            body was compressed is in ``result.compressed``.
        response_body: Text of the last response, empty without a response.
    """

    def __init__(
        self, result: UploadResult, *, payload: bytes, response_body: str = ""
    ) -> None:
        self.result = result
        self.payload = payload
        self.response_body = response_body
        status = "no response" if result.status_code is None else result.status_code
        encoding = "compressed" if result.compressed else "uncompressed"
        message = (
            f"Upload to {result.endpoint} failed: {result.outcome} ({status}) "
            f"after {result.attempts} attempt(s), "
            f"{result.sent_bytes} bytes sent {encoding}"
        )
        if response_body:
            message += f": {response_body[:_MAX_BODY_IN_MESSAGE]}"
        super().__init__(message)

    @property
    def retryable(self) -> bool:
        """Whether sending the same object again later can succeed."""
        return self.result.outcome.retryable


class UploadAuthError(UploadError):
    """The API key is wrong or lacks the scope. Stop, every upload would fail."""


class UploadConflictError(UploadError):
    """The object contradicts stored data. It was **not** stored.

    Not a harmless duplicate: known objects are merged and answered with 201. The
    causes are an ambiguous match, a Station that belongs to another Vorgang, or a
    violated database constraint.
    """


class BackendUnavailableError(RuntimeError):
    """The backend can't take uploads: it is unavailable or rejects the API key.

    Not an `UploadError`, because no object was sent.

    Attributes:
        status: Result of the check, to tell the two causes apart.
    """

    def __init__(self, status: BackendStatus) -> None:
        self.status = status
        super().__init__(f"The backend can't take uploads: {status}")


def classify_response(status_code: int, body: str = "") -> UploadOutcome:
    """Decide what a response to a ``PUT`` of the collector endpoints means.

    Args:
        status_code: The HTTP status code.
        body: The response text. Only looked at for status 500.

    Returns:
        The outcome. Statuses the backend never sends for these endpoints, such as
        200, are ``REJECTED``: they point to a wrong URL, not to a stored object.
    """
    match status_code:
        case HTTPStatus.CREATED:
            return UploadOutcome.STORED
        case HTTPStatus.NOT_MODIFIED:
            return UploadOutcome.UNCHANGED
        case HTTPStatus.UNAUTHORIZED | HTTPStatus.FORBIDDEN:
            return UploadOutcome.UNAUTHORIZED
        case HTTPStatus.CONFLICT:
            return UploadOutcome.CONFLICT
        case HTTPStatus.TOO_MANY_REQUESTS:
            return UploadOutcome.RATE_LIMITED
        case HTTPStatus.INTERNAL_SERVER_ERROR:
            return _classify_internal_error(body)
        case HTTPStatus.REQUEST_TIMEOUT:
            return UploadOutcome.UNAVAILABLE
        case _ if status_code > HTTPStatus.INTERNAL_SERVER_ERROR:
            return UploadOutcome.UNAVAILABLE
        case _:
            return UploadOutcome.REJECTED


def error_from_result(
    result: UploadResult, *, payload: bytes, response_body: str = ""
) -> UploadError:
    """Build the exception that matches a failed upload.

    Args:
        result: The result of the upload; its outcome selects the class.
        payload: The JSON that was sent, before compression.
        response_body: Text of the last response, empty without a response.

    Returns:
        The exception, for the caller to raise.

    Raises:
        ValueError: If the upload was successful.
    """
    if result.outcome.success:
        raise ValueError(f"Not a failed upload: {result.outcome}")
    error_class = {
        UploadOutcome.UNAUTHORIZED: UploadAuthError,
        UploadOutcome.CONFLICT: UploadConflictError,
    }.get(result.outcome, UploadError)
    return error_class(result, payload=payload, response_body=response_body)


def _classify_internal_error(body: str) -> UploadOutcome:
    """Tell permanent data errors from temporary ones in a 500 response.

    The texts are the ``Display`` output of the backend's ``PazufaError``. The
    constraint check is the one ``vorgang_put`` uses to answer 409; the calendar
    endpoint lacks it and answers 500.
    """
    if body.startswith("Validation error:"):
        return UploadOutcome.REJECTED
    if "constraint" in body and "violates" in body:
        return UploadOutcome.CONFLICT
    return UploadOutcome.UNAVAILABLE
