from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from config import ENV


class TokenType:
    ACCESS = "access"
    REFRESH = "refresh"
    DEVICE_ACCESS = "device_access"


class TokenError(Exception):
    """Raised when a JWT is invalid, expired, or of the wrong type."""

    def __init__(self, message: str, *, expired: bool = False) -> None:
        super().__init__(message)
        self.expired = expired


def _now() -> datetime:
    return datetime.now(UTC)


def _encode(payload: dict[str, Any], ttl: timedelta, token_type: str) -> str:
    now = _now()
    data = {
        **payload,
        "type": token_type,
        "iss": ENV.JWT_ISSUER,
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(data, ENV.JWT_SIGNING_KEY, algorithm=ENV.JWT_ALGORITHM)


def create_access_token(
    subject: int, extra: dict[str, Any] | None = None, *, ttl: timedelta | None = None
) -> str:
    payload = {"sub": str(subject), "jti": secrets.token_urlsafe(16), **(extra or {})}
    return _encode(
        payload, ttl or timedelta(minutes=ENV.JWT_ACCESS_TTL_MINUTES), TokenType.ACCESS
    )


def create_device_access_token(
    *, user_id: int, device_id: int, family_id: str, ttl: timedelta | None = None
) -> str:
    """Short-lived bearer for the mobile app. `did`/`fid` are re-checked in the DB on every call."""
    return _encode(
        {
            "sub": str(user_id),
            "did": device_id,
            "fid": family_id,
            "jti": secrets.token_urlsafe(16),
        },
        ttl or timedelta(minutes=ENV.DEVICE_ACCESS_TTL_MINUTES),
        TokenType.DEVICE_ACCESS,
    )


def create_refresh_token(subject: int, *, ttl_days: int | None = None) -> str:
    """Opaque-to-client refresh token. Only its SHA-256 is stored server-side."""
    return _encode(
        {"sub": str(subject), "jti": secrets.token_urlsafe(24)},
        timedelta(days=ttl_days or ENV.JWT_REFRESH_TTL_DAYS),
        TokenType.REFRESH,
    )


def decode_token(token: str, expected_type: str | None = None) -> dict[str, Any]:
    """Decode and validate a token. Raises TokenError on any failure."""
    try:
        data = jwt.decode(
            token,
            ENV.JWT_SIGNING_KEY,
            algorithms=[ENV.JWT_ALGORITHM],
            issuer=ENV.JWT_ISSUER,
            options={"require": ["exp", "iat", "iss", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Token has expired", expired=True) from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError(f"Invalid token: {exc}") from exc

    if expected_type and data.get("type") != expected_type:
        raise TokenError(f"Expected {expected_type} token, got {data.get('type')!r}")
    return data


def create_otp_challenge_token(subject: int, *, ttl_minutes: int = 5) -> str:
    """Short-lived proof that the password step succeeded. Can never act as an access token
    (its `type` is "otp_challenge")."""
    return _encode(
        {"sub": str(subject), "jti": secrets.token_urlsafe(16), "purpose": "otp_challenge"},
        timedelta(minutes=ttl_minutes),
        "otp_challenge",
    )


def decode_otp_challenge_token(token: str) -> dict:
    claims = decode_token(token, expected_type="otp_challenge")
    if claims.get("purpose") != "otp_challenge":
        raise TokenError("Not an OTP challenge token")
    return claims
