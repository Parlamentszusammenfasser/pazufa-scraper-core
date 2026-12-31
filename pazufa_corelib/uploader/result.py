"""Result of an Upload attempt to the Backend."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum, auto


class UploadOutcome(StrEnum):
    """Result of an Upload attempt to the Backend."""

    STORED = auto()
    """Stored as a new object or merged into an existing one."""
    UNCHANGED = auto()
    """The backend already has exactly this object."""
    REJECTED = auto()
    """The backend rejected the upload."""
    CONFLICT = auto()
    """The data contradicts stored data. Nothing was stored, a human has to look."""
    UNAUTHORIZED = auto()
    """The API key is wrong or lacks the scope, so every upload would fail."""
    RATE_LIMITED = auto()
    """Too many requests. The limit is shared by all users of the backend."""
    UNAVAILABLE = auto()
    """Temporary failure of the backend or the network."""

    @property
    def success(self) -> bool:
        """True if the upload was successful."""
        return self in (UploadOutcome.STORED, UploadOutcome.UNCHANGED)

    @property
    def retryable(self) -> bool:
        """Whether sending the same request again can succeed."""
        return self in (UploadOutcome.RATE_LIMITED, UploadOutcome.UNAVAILABLE)


class ValidationOutcome(StrEnum):
    """Result of the checks before an upload. Only ``PASSED`` objects are sent."""

    PASSED = auto()
    """Converted if necessary, and nothing speaks against the upload."""
    INVALID_MODEL = auto()
    """Could not be converted to `api_model`: pydantic's ``ValidationError``."""
    FAILED_CHECK = auto()
    """Valid on its own, but the backend would reject or ignore it:
    `UploadValidationError`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class UploadResult:
    """Everything a scraper needs to record one upload, successful or not.

    Attributes:
        endpoint: Short name of the endpoint, e.g. ``vorgang``.
        outcome: How the last attempt ended.
        status_code: HTTP status of the last attempt, ``None`` without a response.
        attempts: Number of requests sent, at least 1.
        duration_seconds: Time from the first attempt to the end, with waiting.
        payload_bytes: Size of the JSON.
        sent_bytes: Size of the request body, smaller if it was compressed.
        compressed: Whether the upload was compressed or not.
    """

    endpoint: str
    outcome: UploadOutcome
    status_code: int | None
    attempts: int
    duration_seconds: float
    payload_bytes: int
    sent_bytes: int
    compressed: bool


class BackendStatus(StrEnum):
    """Result of the latest Connection Attempt to the Backend."""

    AVAILABLE = auto()
    UNAVAILABLE = auto()
    UNAUTHORIZED = auto()
