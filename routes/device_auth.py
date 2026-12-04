"""
Mobile device authentication. No hardware attestation: identity is a Firebase *anonymous* ID token plus
an installation UUID; the backend then issues its own JWT access token and a rotating refresh token.

  POST   /device/register    Firebase ID token -> device + backend session (idempotent)
  POST   /device/refresh     rotating refresh token -> new session
  PUT    /device/fcm-token   set/rotate push token (never creates a device)
  DELETE /device/fcm-token   remove push token
  GET    /device/status      device/session health for the app
  POST   /device/logout      end the current session

The client-reported signing-certificate SHA-256 is stored as an ADVISORY signal (services/cert_signal.py);
it never gates registration, refresh or any other request. FCM is optional and independent of auth.

All responses use {"success": true, "data": {...}}; errors use services.errors.ApiError.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cache import rate_limiter
from config import ENV
from database import db
from database.models import DeviceProfile, User
from dependencies.auth import get_current_device, get_current_user
from repositories.refresh_token_repository import RefreshTokenRepository
from schemas.device import FcmTokenBody, RefreshBody, RegisterRequest
from services import audit, cert_signal, geo
from services.crypto import encrypt_str, sha256_hex
from services.errors import ApiError, Code
from services.firebase_verifier import check_revoked_and_enabled, verify_firebase_id_token
from services.netutil import client_ip
from services.sessions import issue_pair, rotate

log = logging.getLogger(__name__)
router = APIRouter(prefix="/device", tags=["device"])


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _iso(dt: datetime | None) -> str | None:
    return dt.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z") if dt else None


def _ok(data: dict) -> dict:
    return {"success": True, "data": data}


def _limit(key: str, limit: int, window: int = 60) -> None:
    if ENV.RATE_LIMIT_ENABLED:
        allowed, _ = rate_limiter.hit(key, limit=limit, window=window)
        if not allowed:
            raise ApiError(429, Code.RATE_LIMITED, "Too many requests. Try again shortly.",
                           retryable=True, headers={"Retry-After": str(window)})


def _bearer(request: Request) -> str:
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer ") or not h[7:].strip():
        raise ApiError(401, Code.FIREBASE_TOKEN_MISSING, "Authorization: Bearer <Firebase ID token> is required.")
    return h[7:].strip()


# --------------------------------------------------------------------------- register
def _apply_metadata(d: DeviceProfile, req: RegisterRequest, ip: str) -> None:
    info, screen = req.device, req.device.screen
    for attr, val in {
        "platform": req.platform, "manufacturer": info.manufacturer, "brand": info.brand,
        "device_model": info.model, "device_name": info.name, "os_name": info.os_name,
        "os_version": info.os_version, "sdk_int": info.sdk_int, "cpu_arch": info.cpu_arch,
        "app_version": req.app.version, "build_number": req.app.build_number,
        "release_channel": req.release_channel, "locale": req.locale, "timezone": req.timezone,
        "screen_width": screen.width if screen else None,
        "screen_height": screen.height if screen else None,
        "screen_density": screen.density if screen else None,
    }.items():
        if val is not None:  # never overwrite with fabricated/empty values
            setattr(d, attr, val)
    d.last_ip = ip[:45]
    g = geo.lookup(ip)
    if g["country"]:
        d.geo_country, d.geo_region, d.geo_city = g["country"], g["region"], g["city"]
    d.last_seen_at = _now()


def _set_fcm(session: Session, d: DeviceProfile, token: str) -> None:
    h = sha256_hex(token)
    # one FCM token belongs to exactly one device: release it from any other holder
    session.execute(
        update(DeviceProfile).where(DeviceProfile.fcm_token_hash == h, DeviceProfile.id != d.id)
        .values(fcm_token_encrypted=None, fcm_token_hash=None, fcm_status="none")
    )
    if d.fcm_token_hash != h or d.fcm_status != "valid":
        d.fcm_token_encrypted = encrypt_str(token)
        d.fcm_token_hash = h
        d.fcm_token_updated_at = _now()
        d.fcm_status = "valid"
        d.fcm_failure_count = 0
        d.fcm_last_error = None


def _register_fcm(session: Session, d: DeviceProfile, body: RegisterRequest) -> str:
    """Best effort. Never raises: a push-token problem must not stop device registration."""
    if body.fcm_token_rejected:
        return "ignored"
    if not body.fcm_token:
        return "not_provided"
    try:
        before = d.fcm_token_hash
        with session.begin_nested():
            _set_fcm(session, d, body.fcm_token)
        return "unchanged" if before == d.fcm_token_hash else "registered"
    except Exception:  # noqa: BLE001 - deliberately broad, see docstring
        log.warning("fcm registration failed for device %s", d.public_id, exc_info=True)
        return "failed"


def _find(session: Session, uid: str, inst: str) -> tuple[DeviceProfile | None, DeviceProfile | None]:
    by_uid = session.execute(select(DeviceProfile).where(DeviceProfile.firebase_uid == uid).with_for_update()
                             ).scalar_one_or_none()
    by_inst = session.execute(select(DeviceProfile).where(DeviceProfile.installation_uuid == inst).with_for_update()
                              ).scalar_one_or_none()
    return by_uid, by_inst


def _conflict(uid: str) -> ApiError:
    audit.record("device.identity_conflict", actor_type="device", actor_label=f"firebase:{uid[:8]}…",
                 result="denied", severity="warning", resource_type="device")
    return ApiError(409, Code.IDENTITY_CONFLICT,
                    "This installation identity conflicts with an existing device. Clear app data and register again.")


def _resolve(session: Session, uid: str, body: RegisterRequest) -> DeviceProfile | None:
    """Find the one device this (firebase uid, installation uuid) pair may map to, or fail closed."""
    by_uid, by_inst = _find(session, uid, body.installation_uuid)
    if by_uid is not None and by_inst is not None and by_uid.id != by_inst.id:
        raise _conflict(uid)
    existing = by_uid or by_inst
    if existing is not None and (existing.firebase_uid != uid or existing.installation_uuid != body.installation_uuid
                                 or existing.platform not in (None, body.platform)):
        raise _conflict(uid)
    if existing is not None and existing.revoked:
        audit.record("device.registration_denied", actor_type="device", resource_type="device",
                     resource_id=existing.public_id, result="denied", severity="warning",
                     context={"reason": "revoked"})
        raise ApiError(403, Code.DEVICE_REVOKED, "This device has been revoked.")
    return existing


@router.post("/register")
def register(body: RegisterRequest, request: Request, session: Session = Depends(db.get_db)) -> dict:
    ip = client_ip(request)
    _limit(f"dev-reg:{ip}", ENV.DEVICE_REGISTER_RATE_LIMIT)

    claims = verify_firebase_id_token(_bearer(request))
    uid = claims["sub"]
    _limit(f"dev-reg:uid:{uid}", ENV.DEVICE_REGISTER_RATE_LIMIT)
    check_revoked_and_enabled(uid, int(claims["iat"]))

    existing = _resolve(session, uid, body)

    is_new = existing is None
    device = existing
    if is_new:
        public_id = str(uuid.uuid4())
        user = User(email=f"device+{public_id}@device.local", is_admin=False, email_verified_at=_now())
        device = DeviceProfile(public_id=public_id, firebase_uid=uid, installation_uuid=body.installation_uuid,
                               platform=body.platform, registration_ip=ip[:45])
        try:
            with session.begin_nested():
                session.add(user)
                session.flush()
                device.user_id = user.id
                session.add(device)
                session.flush()
        except IntegrityError:
            # a simultaneous identical registration won the race -> converge on its row
            session.rollback()
            by_uid, by_inst = _find(session, uid, body.installation_uuid)
            if by_uid is None or by_uid.id != getattr(by_inst, "id", None):
                raise _conflict(uid) from None
            device, is_new = by_uid, False
        user_obj = session.get(User, device.user_id)
    else:
        user_obj = session.get(User, device.user_id)

    _apply_metadata(device, body, ip)
    cert = cert_signal.evaluate(body.platform, body.release_channel, body.app.signing_cert_sha256 or [])
    device.cert_signal = cert["status"]
    device.cert_reported_at = _now() if cert["reported"] else device.cert_reported_at
    device.client_signals = {"reported": cert["reported"], "build_mode": body.app.build_mode,
                             "checked_channel": body.release_channel, "matched_channel": cert["matched_channel"]}
    fcm_state = _register_fcm(session, device, body)

    repo = RefreshTokenRepository(session)
    repo.revoke_all_for_device(device.id)  # one live session per installation
    pair = issue_pair(session, user=user_obj, device=device, ip=ip, user_agent=request.headers.get("user-agent"))
    session.commit()

    audit.record("device.registered" if is_new else "device.re_registered", actor_type="device",
                 actor_label=device.public_id, resource_type="device", resource_id=device.public_id,
                 context={"platform": device.platform, "app_version": device.app_version,
                          "channel": device.release_channel, "certificate": cert["status"],
                          "build_mode": body.app.build_mode, "fcm": fcm_state, "new": is_new})
    return _ok({
        "device_id": device.public_id, "user_id": str(user_obj.id),
        "access_token": pair["access_token"], "refresh_token": pair["refresh_token"],
        "token_type": "Bearer", "expires_in": pair["expires_in"],
        "refresh_expires_at": pair["refresh_expires_at"],
        "is_new_device": is_new,
        "certificate": {"status": cert["status"], "advisory": True},
        "fcm": {"status": fcm_state},
    })


# --------------------------------------------------------------------------- refresh
@router.post("/refresh")
def refresh(body: RefreshBody, request: Request, session: Session = Depends(db.get_db)) -> dict:
    ip = client_ip(request)
    _limit(f"dev-refresh:{ip}", 30)

    pair, _user, device = rotate(session, body.refresh_token, ip=ip, user_agent=request.headers.get("user-agent"),
                                 expect_device=True)
    device.last_seen_at = _now()
    device.last_ip = ip[:45]
    session.commit()
    return _ok({
        "device_id": device.public_id, "access_token": pair["access_token"],
        "refresh_token": pair["refresh_token"], "token_type": "Bearer", "expires_in": pair["expires_in"],
        "refresh_expires_at": pair["refresh_expires_at"],
    })


# --------------------------------------------------------------------------- fcm / status / logout
@router.put("/fcm-token")
def update_fcm_token(body: FcmTokenBody, device: DeviceProfile = Depends(get_current_device),
                     session: Session = Depends(db.get_db)) -> dict:
    _limit(f"dev-fcm:{device.id}", 20)
    row = session.get(DeviceProfile, device.id)
    changed = row.fcm_token_hash != sha256_hex(body.fcm_token)
    _set_fcm(session, row, body.fcm_token)
    session.commit()
    if changed:
        audit.record("device.fcm_token_updated", actor_type="device", actor_label=row.public_id,
                     resource_type="device", resource_id=row.public_id)
    return _ok({"fcm_status": row.fcm_status, "updated": changed})


@router.delete("/fcm-token")
def delete_fcm_token(device: DeviceProfile = Depends(get_current_device),
                     session: Session = Depends(db.get_db)) -> dict:
    _limit(f"dev-fcm:{device.id}", 20)
    row = session.get(DeviceProfile, device.id)
    had = row.fcm_token_hash is not None
    row.fcm_token_encrypted = None
    row.fcm_token_hash = None
    row.fcm_status = "none"
    session.commit()
    if had:
        audit.record("device.fcm_token_removed", actor_type="device", actor_label=row.public_id,
                     resource_type="device", resource_id=row.public_id)
    return _ok({"fcm_status": row.fcm_status, "removed": had})


@router.get("/status")
def device_status(device: DeviceProfile = Depends(get_current_device)) -> dict:
    return _ok({
        "device_id": device.public_id, "revoked": device.revoked,
        "fcm_status": device.fcm_status, "server_time": _iso(_now()),
    })


@router.post("/logout")
def logout(request: Request, device: DeviceProfile = Depends(get_current_device),
           user: User = Depends(get_current_user), session: Session = Depends(db.get_db)) -> dict:
    fid = request.state.auth_claims.get("fid")
    n = RefreshTokenRepository(session).revoke_family(fid) if fid else 0
    session.commit()
    return _ok({"sessions_revoked": n})
