"""Uploading Vorgänge and Sitzungen to the backend."""

from .errors import (
    UploadAuthError,
    UploadConflictError,
    UploadError,
    classify_response,
    error_from_result,
)
from .result import UploadOutcome, UploadResult

__all__ = [
    "UploadAuthError",
    "UploadConflictError",
    "UploadError",
    "UploadOutcome",
    "UploadResult",
    "classify_response",
    "error_from_result",
]
