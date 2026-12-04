"""Machine-readable API errors shared by the mobile and admin APIs."""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    """Raised anywhere; converted to a JSON response by the handler in main.py.

    Body shape (always):
        {"success": false, "detail": "<message>",
         "error": {"code": "<machine_code>", "message": "<message>", "retryable": bool,
                   "details": {...}?}}
    `detail` is kept so the admin panel's existing error handling keeps working.
    """

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details
        self.headers = headers or {}

    def body(self, request_id: str | None = None) -> dict[str, Any]:
        err: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.details:
            err["details"] = self.details
        if request_id:
            err["request_id"] = request_id
        return {"success": False, "detail": self.message, "error": err}


# Codes the Flutter client branches on. Keep in sync with docs/FLUTTER_API_CONTRACT.md
class Code:
    # firebase identity
    FIREBASE_TOKEN_MISSING = "firebase_token_missing"
    FIREBASE_TOKEN_INVALID = "firebase_token_invalid"
    FIREBASE_TOKEN_EXPIRED = "firebase_token_expired"
    FIREBASE_WRONG_PROJECT = "firebase_wrong_project"
    FIREBASE_WRONG_PROVIDER = "firebase_wrong_provider"
    FIREBASE_UNAVAILABLE = "firebase_verification_unavailable"
    # attestation
    INTEGRITY_REQUIRED = "integrity_token_required"
    INTEGRITY_INVALID = "integrity_token_invalid"
    INTEGRITY_FAILED = "integrity_verdict_failed"
    INTEGRITY_REPLAY = "integrity_replay"
    INTEGRITY_CHALLENGE_INVALID = "integrity_challenge_invalid"
    INTEGRITY_UNAVAILABLE = "integrity_verification_unavailable"
    CHANNEL_NOT_ALLOWED = "release_channel_not_allowed"
    # device
    IDENTITY_CONFLICT = "device_identity_conflict"
    DEVICE_REVOKED = "device_revoked"
    DEVICE_NOT_FOUND = "device_not_found"
    INTEGRITY_REFRESH_REQUIRED = "integrity_refresh_required"
    # sessions
    ACCESS_TOKEN_MISSING = "access_token_missing"
    ACCESS_TOKEN_INVALID = "access_token_invalid"
    ACCESS_TOKEN_EXPIRED = "access_token_expired"
    REFRESH_TOKEN_INVALID = "refresh_token_invalid"
    REFRESH_TOKEN_EXPIRED = "refresh_token_expired"
    REFRESH_TOKEN_REUSED = "refresh_token_reused"
    SESSION_REVOKED = "session_revoked"
    RATE_LIMITED = "rate_limited"
    VALIDATION = "validation_error"
