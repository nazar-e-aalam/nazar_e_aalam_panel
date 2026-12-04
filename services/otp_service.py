"""Dedicated email OTP for destructive operations.

Binding: administrator + admin session (`sid`) + operation + SHA-256 of the exact scope that was
previewed. Single use (atomic consume), HMAC-hashed at rest, 5 min TTL, 3 attempts, resend
cooldown and an hourly cap. Raw codes are only ever in the email body, never logged/audited.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from config import ENV
from database.models import DestructiveOtp, User
from services import audit
from services.email_service import render_template, send_email
from services.errors import ApiError

HOURLY_CAP = 6


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def scope_hash(scope: Any) -> str:
    return hashlib.sha256(json.dumps(scope, sort_keys=True, default=str).encode()).hexdigest()


def _digest(admin_id: int, operation: str, code: str) -> str:
    key = ENV.JWT_SIGNING_KEY.encode()
    return hmac.new(key, f"{admin_id}|{operation}|{code}".encode(), hashlib.sha256).hexdigest()


def request_otp(session: Session, admin: User, *, session_key: str, operation: str,
                scope: Any, label: str) -> dict[str, Any]:
    now = _now()
    sh = scope_hash(scope)
    audit.record("otp.requested", actor=admin, resource_type="operation", resource_id=operation)

    recent = session.execute(
        select(DestructiveOtp).where(
            DestructiveOtp.admin_id == admin.id, DestructiveOtp.operation == operation,
            DestructiveOtp.session_key == session_key, DestructiveOtp.consumed_at.is_(None),
            DestructiveOtp.scope_hash == sh,
        ).order_by(DestructiveOtp.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    if recent and (now - recent.last_sent_at).total_seconds() < ENV.OTP_RESEND_COOLDOWN_SECONDS:
        wait = ENV.OTP_RESEND_COOLDOWN_SECONDS - int((now - recent.last_sent_at).total_seconds())
        raise ApiError(429, "otp_cooldown", f"Please wait {wait}s before requesting another code.",
                       retryable=True, details={"retry_after": wait})
    sent_last_hour = session.scalar(
        select(func.count()).select_from(DestructiveOtp).where(
            DestructiveOtp.admin_id == admin.id, DestructiveOtp.created_at > now - timedelta(hours=1))
    ) or 0
    if sent_last_hour >= HOURLY_CAP:
        audit.record("otp.rate_limited", actor=admin, result="denied", severity="warning",
                     resource_type="operation", resource_id=operation)
        raise ApiError(429, "otp_rate_limited", "Too many verification codes requested. Try again later.",
                       retryable=True)

    # invalidate any earlier pending code for this admin+operation
    session.execute(
        update(DestructiveOtp).where(
            DestructiveOtp.admin_id == admin.id, DestructiveOtp.operation == operation,
            DestructiveOtp.consumed_at.is_(None),
        ).values(consumed_at=now)
    )
    code = f"{secrets.randbelow(1_000_000):06d}"
    row = DestructiveOtp(
        id=str(uuid.uuid4()), admin_id=admin.id, session_key=session_key, operation=operation,
        scope_hash=sh, otp_hash=_digest(admin.id, operation, code), attempts=0,
        max_attempts=ENV.OTP_MAX_ATTEMPTS, created_at=now, last_sent_at=now,
        expires_at=now + timedelta(seconds=ENV.OTP_TTL_SECONDS),
    )
    session.add(row)
    session.commit()
    audit.record("otp.generated", actor=admin, resource_type="operation", resource_id=operation,
                 context={"otp_id": row.id})

    audit.record("otp.email_attempted", actor=admin, resource_type="operation", resource_id=operation)
    try:
        send_email(
            to=admin.email, subject=f"Nazar-e-Aalam confirmation code: {label}",
            html_body=render_template("otp.html", first_name=admin.first_name or "there", otp=code,
                                      expires_minutes=ENV.OTP_TTL_SECONDS // 60,
                                      purpose=f"confirm: {label}. If you did not request this, change your password now"),
        )
    except Exception as exc:  # noqa: BLE001
        audit.record("otp.email_failed", actor=admin, result="failure", severity="warning",
                     resource_type="operation", resource_id=operation, error_code=type(exc).__name__)
        raise ApiError(502, "otp_email_failed",
                       "Could not send the verification email. Check SMTP settings.", retryable=True) from exc
    audit.record("otp.email_sent", actor=admin, resource_type="operation", resource_id=operation)
    return {"otp_id": row.id, "expires_in": ENV.OTP_TTL_SECONDS,
            "resend_after": ENV.OTP_RESEND_COOLDOWN_SECONDS, "email_hint": _mask(admin.email)}


def _mask(email: str) -> str:
    local, _, dom = email.partition("@")
    return f"{local[:1]}***@{dom}" if dom else "***"


def verify_and_consume(session: Session, admin: User, *, session_key: str, operation: str,
                       scope: Any, otp_id: str, code: str) -> None:
    """Raises ApiError unless the code is right, unexpired, unused and bound to this exact request."""
    now = _now()
    row = session.execute(
        select(DestructiveOtp).where(DestructiveOtp.id == otp_id).with_for_update()
    ).scalar_one_or_none()

    def deny(status: int, c: str, msg: str, **kw):
        audit.record("otp.verification_failed", actor=admin, result="denied", severity="warning",
                     resource_type="operation", resource_id=operation, error_code=c)
        return ApiError(status, c, msg, **kw)

    if (row is None or row.admin_id != admin.id or row.operation != operation
            or not hmac.compare_digest(row.session_key, session_key)
            or not hmac.compare_digest(row.scope_hash, scope_hash(scope))):
        raise deny(403, "otp_invalid", "Verification code does not match this request.")
    if row.consumed_at is not None:
        raise deny(403, "otp_used", "This verification code was already used. Request a new one.")
    if row.expires_at <= now:
        audit.record("otp.expired", actor=admin, result="denied", resource_type="operation", resource_id=operation)
        raise deny(403, "otp_expired", "Verification code expired. Request a new one.")
    if row.attempts >= row.max_attempts:
        raise deny(403, "otp_locked", "Too many incorrect attempts. Request a new code.")

    audit.record("otp.verification_attempted", actor=admin, resource_type="operation", resource_id=operation)
    if not hmac.compare_digest(row.otp_hash, _digest(admin.id, operation, code.strip())):
        row.attempts += 1
        left = row.max_attempts - row.attempts
        session.commit()
        audit.record("otp.incorrect", actor=admin, result="denied", severity="warning",
                     resource_type="operation", resource_id=operation, context={"attempts_left": left})
        raise ApiError(403, "otp_incorrect", f"Incorrect code. {left} attempt(s) left.",
                       details={"attempts_left": left})

    # atomic single-use consume (replay prevention even across workers)
    n = session.execute(
        update(DestructiveOtp).where(DestructiveOtp.id == row.id, DestructiveOtp.consumed_at.is_(None))
        .values(consumed_at=now, verified_at=now)
    ).rowcount
    session.commit()
    if n != 1:
        raise deny(403, "otp_used", "This verification code was already used.")
    audit.record("otp.verified", actor=admin, resource_type="operation", resource_id=operation)
    audit.record("otp.consumed", actor=admin, resource_type="operation", resource_id=operation)
