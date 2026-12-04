"""Mobile device management for the admin panel."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, asc, desc, func, or_, select
from sqlalchemy.orm import Session

from database import db
from database.models import AuditLog, DeviceProfile, FcmDelivery, RefreshToken, User
from database.support import Crash, CrashDiagnostic, CrashEvent, Ticket
from dependencies.auth import require_permission
from repositories.refresh_token_repository import RefreshTokenRepository
from services import audit
from services.crypto import decrypt_str, mask_token
from services.errors import ApiError
from services.fcm_service import send_to_device

router = APIRouter(prefix="/admin/devices", tags=["admin-devices"])
compat = APIRouter(prefix="/administrators", tags=["admin-devices"], include_in_schema=False)

ACTIVE_DAYS = 30
RECENT_HOURS = 24

_CERT_STATES = {"match", "mismatch", "not_reported", "unconfigured", "na"}

SORTS = {
    "last_seen": DeviceProfile.last_seen_at, "registered": DeviceProfile.created_at,
    "model": DeviceProfile.device_model, "platform": DeviceProfile.platform,
    "app_version": DeviceProfile.app_version, "os_version": DeviceProfile.os_version,
    "channel": DeviceProfile.release_channel, "certificate": DeviceProfile.cert_signal,
}


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _iso(dt: datetime | None) -> str | None:
    return dt.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z") if dt else None


def device_status(d: DeviceProfile) -> str:
    if d.revoked:
        return "revoked"
    if d.last_seen_at and d.last_seen_at >= _now() - timedelta(days=ACTIVE_DAYS):
        return "active"
    return "inactive"


def serialize(d: DeviceProfile, *, sensitive: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": d.public_id, "platform": d.platform, "manufacturer": d.manufacturer, "brand": d.brand,
        "model": d.device_model, "name": d.device_name, "os_name": d.os_name, "os_version": d.os_version,
        "sdk_int": d.sdk_int, "cpu_arch": d.cpu_arch, "app_version": d.app_version,
        "build_number": d.build_number, "release_channel": d.release_channel, "locale": d.locale,
        "timezone": d.timezone,
        "screen": {"width": d.screen_width, "height": d.screen_height, "density": d.screen_density},
        "status": device_status(d), "revoked": d.revoked, "revoked_at": _iso(d.revoked_at),
        "revoked_reason": d.revoked_reason,
        "registered_at": _iso(d.created_at), "last_seen_at": _iso(d.last_seen_at),
        # ADVISORY and client-reported; never proof of app integrity. Pre-removal rows hold legacy values.
        "certificate": {
            "status": d.cert_signal if d.cert_signal in _CERT_STATES else "legacy",
            "reported_at": _iso(d.cert_reported_at),
            "build_mode": (d.client_signals or {}).get("build_mode"),
            "reported": (d.client_signals or {}).get("reported") or [],
            "matched_channel": (d.client_signals or {}).get("matched_channel"),
        },
        "fcm": {"status": d.fcm_status, "updated_at": _iso(d.fcm_token_updated_at),
                "last_error": d.fcm_last_error, "failure_count": d.fcm_failure_count,
                "has_token": bool(d.fcm_token_encrypted)},
        "location": {"country": d.geo_country, "region": d.geo_region, "city": d.geo_city,
                     "approximate": True, "source": "IP address (not GPS)"},
        "user_id": d.user_id,
    }
    if sensitive:
        out["firebase_uid"] = d.firebase_uid
        out["installation_uuid"] = d.installation_uuid
        out["registration_ip"] = d.registration_ip
        out["last_ip"] = d.last_ip
    else:
        out["firebase_uid"] = (d.firebase_uid[:6] + "…") if d.firebase_uid else None
        out["installation_uuid"] = (d.installation_uuid[:8] + "…") if d.installation_uuid else None
        out["registration_ip"] = out["last_ip"] = None
    return out


def _can_see_sensitive(user: User) -> bool:
    return any("devices:sensitive" in (r.permissions_json or []) for r in user.roles)


def _get(session: Session, public_id: str) -> DeviceProfile:
    d = session.execute(select(DeviceProfile).where(DeviceProfile.public_id == public_id)).scalar_one_or_none()
    if d is None:
        raise ApiError(404, "device_not_found", "Device not found.")
    return d


# --------------------------------------------------------------------------- stats
@router.get("/stats")
def stats(_: User = Depends(require_permission("devices:read")), session: Session = Depends(db.get_db)) -> dict:
    now = _now()
    D = DeviceProfile

    def count(*conds) -> int:
        return int(session.scalar(select(func.count()).select_from(D).where(*conds)) or 0)

    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    dist = lambda col: [  # noqa: E731
        {"value": v or "unknown", "count": int(c)}
        for v, c in session.execute(select(col, func.count()).group_by(col).order_by(func.count().desc())).all()
    ]
    return {
        "total": count(), "active": count(D.revoked.is_(False), D.last_seen_at >= now - timedelta(days=ACTIVE_DAYS)),
        "android": count(D.platform == "android"), "ios": count(D.platform == "ios"),
        "registered_today": count(D.created_at >= today),
        "recently_active": count(D.revoked.is_(False), D.last_seen_at >= now - timedelta(hours=RECENT_HOURS)),
        "cert_match": count(D.cert_signal == "match"), "cert_mismatch": count(D.cert_signal == "mismatch"), "revoked": count(D.revoked.is_(True)),
        "fcm_valid": count(D.fcm_status == "valid", D.revoked.is_(False)),
        "app_versions": dist(D.app_version), "release_channels": dist(D.release_channel),
        "definitions": {"active": f"seen in the last {ACTIVE_DAYS} days and not revoked",
                        "recently_active": f"seen in the last {RECENT_HOURS} hours",
                        "registered_today": "since 00:00 UTC"},
    }


@compat.get("/devices/stats")
def legacy_stats(_: User = Depends(require_permission("devices:read")), session: Session = Depends(db.get_db)) -> dict:
    a = int(session.scalar(select(func.count()).select_from(DeviceProfile).where(DeviceProfile.platform == "android")) or 0)
    i = int(session.scalar(select(func.count()).select_from(DeviceProfile).where(DeviceProfile.platform == "ios")) or 0)
    return {"total": a + i, "android": a, "ios": i}


# --------------------------------------------------------------------------- list
@router.get("")
def list_devices(
    user: User = Depends(require_permission("devices:read")),
    session: Session = Depends(db.get_db),
    skip: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=200),
    search: str | None = Query(None, max_length=120),
    sort: Literal[tuple(SORTS)] = "last_seen",  # type: ignore[valid-type]
    order: Literal["asc", "desc"] = "desc",
    platform: Literal["android", "ios"] | None = None,
    app_version: str | None = Query(None, max_length=50),
    release_channel: str | None = Query(None, max_length=20),
    status: Literal["active", "inactive", "revoked"] | None = None,
    certificate: Literal["match", "mismatch", "not_reported", "unconfigured", "na"] | None = None,
    fcm: Literal["valid", "invalid", "none"] | None = None,
    registered_from: datetime | None = None, registered_to: datetime | None = None,
) -> dict:
    D = DeviceProfile
    conds = []
    if search:
        like = f"%{search.strip()}%"
        conds.append(or_(D.device_model.ilike(like), D.manufacturer.ilike(like), D.brand.ilike(like),
                         D.public_id.ilike(like), D.app_version.ilike(like), D.geo_city.ilike(like),
                         D.geo_country.ilike(like), D.device_name.ilike(like)))
    if platform:
        conds.append(D.platform == platform)
    if app_version:
        conds.append(D.app_version == app_version)
    if release_channel:
        conds.append(D.release_channel == release_channel)
    if certificate:
        conds.append(D.cert_signal == certificate)
    if fcm:
        conds.append(D.fcm_status == fcm)
    cutoff = _now() - timedelta(days=ACTIVE_DAYS)
    if status == "revoked":
        conds.append(D.revoked.is_(True))
    elif status == "active":
        conds += [D.revoked.is_(False), D.last_seen_at >= cutoff]
    elif status == "inactive":
        conds += [D.revoked.is_(False), or_(D.last_seen_at.is_(None), D.last_seen_at < cutoff)]
    if registered_from:
        conds.append(D.created_at >= registered_from.replace(tzinfo=None))
    if registered_to:
        conds.append(D.created_at <= registered_to.replace(tzinfo=None))

    where = and_(*conds) if conds else True
    total = int(session.scalar(select(func.count()).select_from(D).where(where)) or 0)
    col = SORTS[sort]
    rows = session.execute(
        select(D).where(where).order_by((desc if order == "desc" else asc)(col), desc(D.id)).offset(skip).limit(limit)
    ).scalars().all()
    sens = _can_see_sensitive(user)
    return {"items": [serialize(d, sensitive=sens) for d in rows], "total": total, "skip": skip, "limit": limit}


@router.get("/filters")
def filter_options(_: User = Depends(require_permission("devices:read")), session: Session = Depends(db.get_db)) -> dict:
    def distinct(col):
        return [v for (v,) in session.execute(select(col).where(col.is_not(None)).distinct().order_by(col)).all()]
    return {"app_versions": distinct(DeviceProfile.app_version),
            "release_channels": distinct(DeviceProfile.release_channel)}


# --------------------------------------------------------------------------- detail
@router.get("/{public_id}")
def detail(public_id: str, user: User = Depends(require_permission("devices:read")),
           session: Session = Depends(db.get_db)) -> dict:
    d = _get(session, public_id)
    sens = _can_see_sensitive(user)
    sessions = session.execute(
        select(RefreshToken).where(RefreshToken.device_id == d.id, RefreshToken.revoked.is_(False),
                                   RefreshToken.expires_at > _now()).order_by(RefreshToken.id.desc()).limit(10)
    ).scalars().all()
    tickets = session.execute(select(Ticket).where(Ticket.user_id == d.user_id).order_by(Ticket.created_at.desc()).limit(20)
                              ).scalars().all()
    crash_rows = session.execute(
        select(Crash.id, Crash.exception, Crash.version, func.count(CrashEvent.id), func.max(CrashEvent.created_at))
        .join(CrashDiagnostic, CrashDiagnostic.group_id == Crash.id)
        .join(CrashEvent, CrashEvent.id == CrashDiagnostic.event_id)
        .where(CrashEvent.user_id == d.user_id).group_by(Crash.id, Crash.exception, Crash.version).limit(20)
    ).all()
    deliveries = session.execute(select(FcmDelivery).where(FcmDelivery.device_id == d.id).order_by(FcmDelivery.id.desc()).limit(15)
                                 ).scalars().all()
    history = session.execute(
        select(AuditLog).where(or_(and_(AuditLog.resource_type == "device", AuditLog.resource_id == d.public_id),
                                   AuditLog.actor_label == d.public_id)).order_by(AuditLog.created_at.desc()).limit(25)
    ).scalars().all()
    return {
        "device": serialize(d, sensitive=sens), "can_see_sensitive": sens,
        "sessions": [{"id": s.family_id, "created_at": _iso(s.created_at), "expires_at": _iso(s.expires_at),
                      "last_ip": s.ip_address if sens else None, "user_agent": s.user_agent} for s in sessions],
        "tickets": [{"id": t.id, "title": t.title, "status": t.status, "category": t.category,
                     "created_at": _iso(t.created_at)} for t in tickets],
        "crashes": [{"id": c[0], "exception": c[1], "version": c[2], "events": int(c[3]), "last_at": _iso(c[4])}
                    for c in crash_rows],
        "notifications": [{"kind": x.kind, "status": x.status, "attempts": x.attempts, "error_code": x.error_code,
                           "at": _iso(x.created_at)} for x in deliveries],
        "activity": [{"id": a.id, "at": _iso(a.created_at), "action": a.action, "result": a.result,
                      "severity": a.severity} for a in history],
    }


# --------------------------------------------------------------------------- actions
class ReasonBody(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


@router.post("/{public_id}/revoke")
def revoke(public_id: str, body: ReasonBody, actor: User = Depends(require_permission("devices:write")),
           session: Session = Depends(db.get_db)) -> dict:
    d = _get(session, public_id)
    if d.revoked:
        return {"ok": True, "already": True}
    d.revoked, d.revoked_at, d.revoked_reason, d.revoked_by_id = True, _now(), body.reason, actor.id
    n = RefreshTokenRepository(session).revoke_all_for_device(d.id)
    session.commit()
    audit.record("device.revoked", actor=actor, resource_type="device", resource_id=d.public_id, severity="warning",
                 context={"reason": body.reason, "sessions_revoked": n})
    return {"ok": True, "sessions_revoked": n}


@router.post("/{public_id}/restore")
def restore(public_id: str, actor: User = Depends(require_permission("devices:write")),
            session: Session = Depends(db.get_db)) -> dict:
    d = _get(session, public_id)
    d.revoked, d.revoked_at, d.revoked_reason, d.revoked_by_id = False, None, None, None
    session.commit()
    audit.record("device.restored", actor=actor, resource_type="device", resource_id=d.public_id, severity="notice")
    return {"ok": True}


@router.post("/{public_id}/sessions/revoke")
def revoke_sessions(public_id: str, actor: User = Depends(require_permission("devices:write")),
                    session: Session = Depends(db.get_db)) -> dict:
    d = _get(session, public_id)
    n = RefreshTokenRepository(session).revoke_all_for_device(d.id)
    session.commit()
    audit.record("device.sessions_revoked", actor=actor, resource_type="device", resource_id=d.public_id,
                 severity="notice", context={"sessions_revoked": n})
    return {"ok": True, "sessions_revoked": n}


class TestPush(BaseModel):
    title: str = Field(default="Nazar-e-Aalam test", min_length=1, max_length=120)
    body: str = Field(default="Test notification from the admin panel.", min_length=1, max_length=300)


@router.post("/{public_id}/test-notification")
def test_notification(public_id: str, body: TestPush, request: Request,
                      actor: User = Depends(require_permission("devices:fcm-test")),
                      session: Session = Depends(db.get_db)) -> dict:
    d = _get(session, public_id)
    res = send_to_device(session, d, title=body.title, body=body.body, data={"type": "admin_test"}, kind="admin_test")
    audit.record("device.fcm_test", actor=actor, resource_type="device", resource_id=d.public_id,
                 result="success" if res.get("ok") else "failure",
                 error_code=res.get("error_code"), context={"attempts": res.get("attempts")})
    if not res.get("ok"):
        raise ApiError(502 if res.get("error_code") != "no_valid_token" else 409, "fcm_send_failed",
                       f"Notification not delivered ({res.get('error_code')}).",
                       retryable=res.get("error_code") not in ("no_valid_token", "device_revoked"),
                       details={"error_code": res.get("error_code"), "attempts": res.get("attempts")})
    return {"ok": True, "attempts": res["attempts"]}


@router.post("/{public_id}/reveal-fcm-token")
def reveal_fcm_token(public_id: str, actor: User = Depends(require_permission("devices:sensitive")),
                     session: Session = Depends(db.get_db)) -> dict:
    d = _get(session, public_id)
    token = decrypt_str(d.fcm_token_encrypted) if d.fcm_token_encrypted else None
    audit.record("device.fcm_token_revealed", actor=actor, resource_type="device", resource_id=d.public_id,
                 severity="warning", result="success" if token else "failure",
                 context={"masked": mask_token(token)})
    if not token:
        raise ApiError(404, "no_fcm_token", "This device has no stored FCM token.")
    return {"fcm_token": token, "masked": mask_token(token)}


class DeleteBody(BaseModel):
    confirm: str = Field(min_length=1, max_length=64)


@router.delete("/{public_id}")
def delete_device(public_id: str, body: DeleteBody, actor: User = Depends(require_permission("devices:delete")),
                  session: Session = Depends(db.get_db)) -> dict:
    d = _get(session, public_id)
    if body.confirm != d.public_id:
        raise ApiError(400, "confirmation_mismatch", "Type the device ID exactly to confirm deletion.")
    snapshot = {"platform": d.platform, "model": d.device_model, "app_version": d.app_version}
    user = session.get(User, d.user_id)
    session.delete(d)  # refresh_tokens / fcm_deliveries cascade
    if user is not None and not user.is_admin:
        session.delete(user)  # device-owned guest account; cascades tickets/crash events of this device
    session.commit()
    audit.record("device.deleted", actor=actor, resource_type="device", resource_id=public_id, severity="critical",
                 context=snapshot)
    return {"ok": True}
