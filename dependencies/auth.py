from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import ENV
from database import db
from database.models import DeviceProfile, RefreshToken, User
from security._jwt import TokenError, TokenType, decode_token
from services.errors import ApiError, Code
from services.netutil import client_ip

_bearer = HTTPBearer(auto_error=False)


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _unauth(code: str, message: str) -> ApiError:
    return ApiError(401, code, message, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(db.get_db),
) -> User:
    """
    Resolve the caller from a backend-issued Bearer token.

    * `access`        admin panel session
    * `device_access` mobile installation session. The DB is re-checked on EVERY call so a
                      revoked device / revoked session stops working immediately even though
                      the JWT itself is still unexpired.
    Firebase ID tokens are NOT accepted here; they are only exchanged at /device/register.
    """
    if credentials is None or not credentials.credentials:
        raise _unauth(Code.ACCESS_TOKEN_MISSING, "Authentication required.")
    try:
        claims = decode_token(credentials.credentials)
    except TokenError as exc:
        if exc.expired:
            raise _unauth(Code.ACCESS_TOKEN_EXPIRED, "Access token expired.") from exc
        raise _unauth(Code.ACCESS_TOKEN_INVALID, "Invalid access token.") from exc

    ttype = claims.get("type")
    try:
        user_id = int(claims["sub"])
    except (KeyError, ValueError, TypeError) as exc:
        raise _unauth(Code.ACCESS_TOKEN_INVALID, "Invalid access token.") from exc

    user = session.get(User, user_id)
    if user is None:
        raise _unauth(Code.ACCESS_TOKEN_INVALID, "Account no longer exists.")
    if user.expired_at and user.expired_at <= _utcnow():
        raise _unauth(Code.ACCESS_TOKEN_INVALID, "Account expired.")

    if ttype == TokenType.ACCESS:
        request.state.auth_claims = claims
        return user

    if ttype == TokenType.DEVICE_ACCESS:
        device = session.get(DeviceProfile, claims.get("did"))
        if device is None or device.user_id != user.id:
            raise _unauth(Code.ACCESS_TOKEN_INVALID, "Device not found.")
        if device.revoked:
            raise ApiError(403, Code.DEVICE_REVOKED, "This device has been revoked.")
        alive = session.scalar(
            select(RefreshToken.id).where(
                RefreshToken.family_id == claims.get("fid"),
                RefreshToken.revoked.is_(False),
                RefreshToken.expires_at > _utcnow(),
            ).limit(1)
        )
        if not alive:
            raise _unauth(Code.SESSION_REVOKED, "Session was revoked. Please re-register the device.")
        now = _utcnow()
        if not device.last_seen_at or (now - device.last_seen_at) > timedelta(minutes=5):
            device.last_seen_at = now
            device.last_ip = client_ip(request)[:45]
            session.commit()
        request.state.device = device
        request.state.auth_claims = claims
        return user

    raise _unauth(Code.ACCESS_TOKEN_INVALID, "Invalid access token.")


def get_current_device(request: Request, user: User = Depends(get_current_user)) -> DeviceProfile:
    device = getattr(request.state, "device", None)
    if device is None:
        raise ApiError(403, "device_token_required", "A mobile device session is required.")
    return device


def require_admin(request: Request, user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    claims = getattr(request.state, "auth_claims", {}) or {}
    if claims.get("type") == TokenType.DEVICE_ACCESS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    return user


def user_permissions(user: User) -> set[str]:
    codes: set[str] = set()
    for r in user.roles:
        codes.update(r.permissions_json or [])
    return codes


def require_permission(perm: str):
    """Dependency factory: admin + role permission. Denied attempts are audited."""

    def _check(request: Request, user: User = Depends(require_admin)) -> User:
        if perm not in user_permissions(user):
            from services import audit

            audit.record(
                "auth.access_denied", actor=user, result="denied", severity="warning",
                resource_type="endpoint", resource_id=f"{request.method} {request.url.path}",
                context={"required_permission": perm},
            )
            raise ApiError(403, "permission_denied", f"Missing permission: {perm}",
                           details={"required_permission": perm})
        return user

    return _check


def require_recent_auth(minutes: int | None = None):
    """Requires that the admin's password+OTP login happened within `minutes`."""
    window = minutes or ENV.DESTRUCTIVE_REAUTH_MINUTES

    def _check(request: Request, user: User = Depends(require_admin)) -> User:
        aat = (getattr(request.state, "auth_claims", {}) or {}).get("aat")
        if not isinstance(aat, int) or datetime.now(UTC).timestamp() - aat > window * 60:
            raise ApiError(
                401, "reauth_required",
                f"Please sign in again — this action needs a login from the last {window} minutes.",
            )
        return user

    return _check


def session_key(request: Request) -> str:
    """Stable id of the admin session (survives access-token refresh)."""
    c = getattr(request.state, "auth_claims", {}) or {}
    return str(c.get("sid") or c.get("jti") or "")
