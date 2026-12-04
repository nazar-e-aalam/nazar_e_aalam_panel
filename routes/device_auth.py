"""
Mobile device authentication.

  POST /device/challenge   Firebase ID token -> single-use attestation nonce
  POST /device/register    Firebase ID token + attestation -> device + backend session (idempotent)
  POST /device/refresh     rotating refresh token -> new session
  PUT  /device/fcm-token   update push token (token rotation never creates a device)
  GET  /device/status      device/session health for the app
  POST /device/logout      end the current session

All responses use {"success": true, "data": {...}}; errors use services.errors.ApiError.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cache import rate_limiter
from config import ENV
from database import db
from database.models import DeviceProfile, IntegrityChallenge, User
from dependencies.auth import get_current_device, get_current_user
from repositories.refresh_token_repository import RefreshTokenRepository
from schemas.device import ChallengeRequest, FcmTokenBody, RefreshBody, RegisterRequest
from services import audit, geo, play_integrity as attest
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


def _integrity_refresh_after(device: DeviceProfile) -> datetime | None:
    if device.integrity_verified_at is None:
        return None
    return device.integrity_verified_at + timedelta(days=ENV.INTEGRITY_REFRESH_DAYS)


# --------------------------------------------------------------------------- challenge
@router.post("/challenge")
def challenge(body: ChallengeRequest, request: Request, session: Session = Depends(db.get_db)) -> dict:
    ip = client_ip(request)
    _limit(f"dev-chal:{ip}", ENV.DEVICE_REGISTER_RATE_LIMIT * 3)
    claims = verify_firebase_id_token(_bearer(request))
    uid = claims["sub"]
    _limit(f"dev-chal:uid:{uid}", ENV.DEVICE_REGISTER_RATE_LIMIT)

    nonce = attest.new_challenge()
    now = _now()
    session.add(IntegrityChallenge(
        nonce_hash=attest.hash_challenge(nonce), firebase_uid=uid, platform=body.platform,
        created_at=now, expires_at=now + timedelta(seconds=ENV.INTEGRITY_CHALLENGE_TTL_SECONDS),
    ))
    # opportunistic cleanup of old nonces keeps the table small
    session.execute(IntegrityChallenge.__table__.delete().where(IntegrityChallenge.expires_at < now - timedelta(days=1)))
    session.commit()
    return _ok({"challenge": nonce, "expires_in": ENV.INTEGRITY_CHALLENGE_TTL_SECONDS})


def _consume_challenge(session: Session, nonce: str, uid: str, platform: str) -> None:
    """Atomic single use: exactly one request can flip consumed_at from NULL."""
    h = attest.hash_challenge(nonce)
    now = _now()
    n = session.execute(
        update(IntegrityChallenge).where(
            IntegrityChallenge.nonce_hash == h, IntegrityChallenge.firebase_uid == uid,
            IntegrityChallenge.platform == platform, IntegrityChallenge.consumed_at.is_(None),
            IntegrityChallenge.expires_at > now,
        ).values(consumed_at=now)
    ).rowcount
    if n == 1:
        return
    row = session.get(IntegrityChallenge, h)
    if row is not None and row.consumed_at is not None:
        raise ApiError(403, Code.INTEGRITY_REPLAY, "This attestation was already used. Request a new challenge.")
    raise ApiError(400, Code.INTEGRITY_CHALLENGE_INVALID, "Challenge is unknown, expired or not yours.")


def _claim_app_check_token(session: Session, token: str, uid: str) -> None:
    now = _now()
    try:
        with session.begin_nested():
            session.add(IntegrityChallenge(
                nonce_hash=sha256_hex("appcheck|" + token), firebase_uid=uid, platform="ios",
                created_at=now, expires_at=now + timedelta(days=1), consumed_at=now,
            ))
    except IntegrityError as exc:
        raise ApiError(403, Code.INTEGRITY_REPLAY, "This App Check token was already used.") from exc


# --------------------------------------------------------------------------- register
def _attest(session: Session, req: RegisterRequest, uid: str, ip: str) -> tuple[str, str | None, dict]:
    """Returns (status, provider, details). Raises ApiError when attestation fails closed."""
    policy = attest.policy_for(req.release_channel, req.platform)
    if not policy.allowed:
        raise ApiError(403, Code.CHANNEL_NOT_ALLOWED,
                       f"Release channel '{req.release_channel}' is not accepted: {policy.why_disabled}.")

    if req.platform == "android":
        if not ENV.PLAY_INTEGRITY_ENFORCE:
            if not req.integrity_token:
                return "unverified", None, {"enforced": False}
        if not req.integrity_token or not req.challenge:
            raise ApiError(400, Code.INTEGRITY_REQUIRED, "integrity_token and challenge are required on Android.")
        payload = attest.decode_with_google(req.integrity_token, ENV.ANDROID_PACKAGE_NAME)
        verdict = attest.evaluate_play_payload(
            payload, policy, expected_challenge=req.challenge, package_name=ENV.ANDROID_PACKAGE_NAME)
    else:
        if not ENV.IOS_APP_CHECK_ENFORCE and not req.app_check_token:
            return "unverified", None, {"enforced": False}
        if not req.app_check_token:
            raise ApiError(400, Code.INTEGRITY_REQUIRED, "app_check_token is required on iOS.")
        verdict = attest.verify_app_check_token(req.app_check_token)

    if not verdict.ok:
        audit.record("device.integrity_failed", actor_type="device", actor_label=f"firebase:{uid[:8]}…",
                     result="denied", severity="warning", resource_type="device",
                     context={"channel": req.release_channel, "reasons": verdict.reasons, **verdict.details})
        if ENV.PLAY_INTEGRITY_ENFORCE or req.platform == "ios" and ENV.IOS_APP_CHECK_ENFORCE:
            raise ApiError(403, Code.INTEGRITY_FAILED, "Device or app integrity could not be verified.",
                           details={"reasons": verdict.reasons})
        return "failed", verdict.provider, {**verdict.details, "reasons": verdict.reasons, "enforced": False}

    # replay gate LAST, only for evidence that passed
    if req.platform == "android":
        _consume_challenge(session, req.challenge, uid, "android")  # type: ignore[arg-type]
    else:
        _claim_app_check_token(session, req.app_check_token, uid)  # type: ignore[arg-type]
    return "verified", verdict.provider, verdict.details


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
    status, provider, details = _attest(session, body, uid, ip)
    session.commit()  # persist the single-use consumption even if a later step rolls back
    existing = _resolve(session, uid, body)  # re-read under lock after the (slow) network round trip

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
    if body.fcm_token:
        _set_fcm(session, device, body.fcm_token)
    device.integrity_status = status
    device.integrity_provider = provider
    device.integrity_details = details
    if status == "verified":
        device.integrity_verified_at = _now()

    repo = RefreshTokenRepository(session)
    repo.revoke_all_for_device(device.id)  # one live session per installation
    pair = issue_pair(session, user=user_obj, device=device, ip=ip, user_agent=request.headers.get("user-agent"))
    session.commit()

    audit.record("device.registered" if is_new else "device.re_registered", actor_type="device",
                 actor_label=device.public_id, resource_type="device", resource_id=device.public_id,
                 context={"platform": device.platform, "app_version": device.app_version,
                          "channel": device.release_channel, "integrity": status, "new": is_new})
    return _ok({
        "device_id": device.public_id, "user_id": str(user_obj.id),
        "access_token": pair["access_token"], "refresh_token": pair["refresh_token"],
        "token_type": "Bearer", "expires_in": pair["expires_in"],
        "refresh_expires_at": pair["refresh_expires_at"],
        "is_new_device": is_new, "integrity_verified": status == "verified",
        "integrity_refresh_after": _iso(_integrity_refresh_after(device)),
    })


# --------------------------------------------------------------------------- refresh
@router.post("/refresh")
def refresh(body: RefreshBody, request: Request, session: Session = Depends(db.get_db)) -> dict:
    ip = client_ip(request)
    _limit(f"dev-refresh:{ip}", 30)

    def check(device: DeviceProfile) -> None:
        due = _integrity_refresh_after(device)
        enforced = ENV.PLAY_INTEGRITY_ENFORCE if device.platform == "android" else ENV.IOS_APP_CHECK_ENFORCE
        if enforced and (due is None or due <= _now()):
            raise ApiError(403, Code.INTEGRITY_REFRESH_REQUIRED,
                           "Device integrity must be re-verified. Call /device/challenge then /device/register.")

    pair, _user, device = rotate(session, body.refresh_token, ip=ip, user_agent=request.headers.get("user-agent"),
                                 expect_device=True, device_check=check)
    device.last_seen_at = _now()
    device.last_ip = ip[:45]
    session.commit()
    return _ok({
        "device_id": device.public_id, "access_token": pair["access_token"],
        "refresh_token": pair["refresh_token"], "token_type": "Bearer", "expires_in": pair["expires_in"],
        "refresh_expires_at": pair["refresh_expires_at"],
        "integrity_refresh_after": _iso(_integrity_refresh_after(device)),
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


@router.get("/status")
def device_status(device: DeviceProfile = Depends(get_current_device)) -> dict:
    return _ok({
        "device_id": device.public_id, "revoked": device.revoked,
        "integrity_status": device.integrity_status,
        "integrity_verified_at": _iso(device.integrity_verified_at),
        "integrity_refresh_after": _iso(_integrity_refresh_after(device)),
        "fcm_status": device.fcm_status, "server_time": _iso(_now()),
    })


@router.post("/logout")
def logout(request: Request, device: DeviceProfile = Depends(get_current_device),
           user: User = Depends(get_current_user), session: Session = Depends(db.get_db)) -> dict:
    fid = request.state.auth_claims.get("fid")
    n = RefreshTokenRepository(session).revoke_family(fid) if fid else 0
    session.commit()
    return _ok({"sessions_revoked": n})
