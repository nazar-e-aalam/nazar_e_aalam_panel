"""Backend session issuance: short-lived access JWT + rotating, hashed, reuse-detected refresh token."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from config import ENV
from database.models import DeviceProfile, User
from repositories.refresh_token_repository import RefreshTokenRepository
from security._jwt import (
    TokenError,
    create_access_token,
    create_device_access_token,
    create_refresh_token,
    decode_token,
)
from services import audit
from services.errors import ApiError, Code


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def issue_pair(
    session: Session, *, user: User, device: DeviceProfile | None, ip: str | None,
    user_agent: str | None, family_id: str | None = None, auth_at: datetime | None = None,
) -> dict[str, Any]:
    """Create a new refresh row + access token. Caller commits."""
    ttl_days = ENV.DEVICE_REFRESH_TTL_DAYS if device else ENV.JWT_REFRESH_TTL_DAYS
    raw = create_refresh_token(user.id, ttl_days=ttl_days)
    expires = _now() + timedelta(days=ttl_days)
    auth_at = auth_at or _now()
    row = RefreshTokenRepository(session).issue(
        user_id=user.id, raw_token=raw, expires_at=expires, user_agent=user_agent,
        ip_address=ip, family_id=family_id, device_id=device.id if device else None,
        auth_at=auth_at,
    )
    if device:
        access = create_device_access_token(user_id=user.id, device_id=device.id, family_id=row.family_id)
        ttl_s = ENV.DEVICE_ACCESS_TTL_MINUTES * 60
    else:
        aat = int(auth_at.replace(tzinfo=UTC).timestamp())
        access = create_access_token(
            user.id, extra={"admin": True, "sid": row.family_id, "aat": aat},
        )
        ttl_s = ENV.JWT_ACCESS_TTL_MINUTES * 60
    return {
        "access_token": access, "refresh_token": raw, "token_type": "Bearer",
        "expires_in": ttl_s,
        "refresh_expires_at": expires.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z"),
        "family_id": row.family_id,
    }


def rotate(session: Session, raw_refresh: str, *, ip: str | None, user_agent: str | None,
           expect_device: bool | None = None, device_check=None) -> tuple[dict[str, Any], User, DeviceProfile | None]:
    """Validate + rotate a refresh token. Raises ApiError with a precise code.

    A refresh token that was already rotated being presented again means it was copied, so the
    entire family (every descendant) is revoked and the event is audited as critical.
    """
    try:
        decode_token(raw_refresh, expected_type="refresh")
    except TokenError as exc:
        code = Code.REFRESH_TOKEN_EXPIRED if exc.expired else Code.REFRESH_TOKEN_INVALID
        raise ApiError(401, code, "Refresh token is not valid." if not exc.expired else "Refresh token expired.") from exc

    repo = RefreshTokenRepository(session)
    row = repo.get_for_update(raw_refresh)
    if row is None:
        raise ApiError(401, Code.REFRESH_TOKEN_INVALID, "Refresh token is not valid.")
    if row.rotated_at is not None:
        n = repo.revoke_family(row.family_id, reuse=True)
        session.commit()
        audit.record(
            "auth.refresh_reuse_detected", actor=row.user_id, actor_type="device" if row.device_id else "admin",
            severity="critical", result="denied", resource_type="session", resource_id=row.family_id,
            context={"sessions_revoked": n},
        )
        raise ApiError(401, Code.REFRESH_TOKEN_REUSED,
                       "This refresh token was already used. The session was revoked; sign in again.")
    if row.revoked:
        raise ApiError(401, Code.SESSION_REVOKED, "Session was revoked.")
    if row.expires_at <= _now():
        raise ApiError(401, Code.REFRESH_TOKEN_EXPIRED, "Refresh token expired.")

    user = session.get(User, row.user_id)
    if user is None:
        raise ApiError(401, Code.REFRESH_TOKEN_INVALID, "Account no longer exists.")
    device = session.get(DeviceProfile, row.device_id) if row.device_id else None
    if expect_device is True and device is None:
        raise ApiError(401, Code.REFRESH_TOKEN_INVALID, "Not a device session.")
    if expect_device is False and device is not None:
        raise ApiError(401, Code.REFRESH_TOKEN_INVALID, "Not an admin session.")
    if device is not None and device.revoked:
        repo.revoke_family(row.family_id)
        session.commit()
        raise ApiError(403, Code.DEVICE_REVOKED, "This device has been revoked.")
    if device is not None and device_check is not None:
        device_check(device)  # may raise (e.g. integrity refresh required) BEFORE anything rotates

    row.rotated_at = _now()
    row.revoked = True
    row.revoked_at = row.rotated_at
    pair = issue_pair(session, user=user, device=device, ip=ip, user_agent=user_agent,
                      family_id=row.family_id, auth_at=row.auth_at)
    return pair, user, device
