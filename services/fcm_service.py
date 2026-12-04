"""Firebase Cloud Messaging via the Firebase Admin SDK."""

from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from config import ENV
from database import db
from database.models import DeviceProfile, FcmDelivery
from services.crypto import decrypt_str

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BASE_DELAY = 1.0
MAX_DELAY = 8.0

PERMANENT = {"UnregisteredError", "SenderIdMismatchError", "InvalidArgumentError"}
TRANSIENT = {
    "UnavailableError", "InternalError", "QuotaExceededError", "DeadlineExceededError",
    "ThirdPartyAuthError", "ConnectionError", "Timeout", "ServiceUnavailable",
}

_app = None
_app_lock = threading.Lock()
# Test seam: callable(token, title, body, data) -> message_id. Raises exceptions by class name.
_send_override: Callable[..., str] | None = None
_sleep: Callable[[float], None] = time.sleep


class FcmUnavailable(RuntimeError):
    pass


def ensure_firebase_app():
    global _app
    with _app_lock:
        if _app is not None:
            return _app
        try:
            import firebase_admin
            from firebase_admin import credentials
        except ImportError as exc:
            raise FcmUnavailable("firebase-admin is not installed") from exc
        if not ENV.FIREBASE_CREDENTIALS_FILE:
            raise FcmUnavailable("FIREBASE_CREDENTIALS_FILE is not configured")
        cred = credentials.Certificate(ENV.FIREBASE_CREDENTIALS_FILE)
        _app = firebase_admin.initialize_app(
            cred, {"projectId": ENV.FIREBASE_PROJECT_ID or None}, name="nea-fcm"
        )
        return _app


def classify_error(exc: BaseException) -> str:
    """'permanent' | 'transient' | 'unknown'"""
    name = type(exc).__name__
    if name in PERMANENT:
        return "permanent"
    if name in TRANSIENT:
        return "transient"
    return "unknown"


def _raw_send(token: str, title: str, body: str, data: dict[str, str]) -> str:
    if _send_override is not None:
        return _send_override(token, title, body, data)
    from firebase_admin import messaging

    msg = messaging.Message(
        token=token,
        notification=messaging.Notification(title=title, body=body),
        data={k: str(v) for k, v in data.items()},
        android=messaging.AndroidConfig(priority="high"),
    )
    return messaging.send(msg, app=ensure_firebase_app())


def send_with_retry(token: str, title: str, body: str, data: dict[str, str]) -> dict[str, Any]:
    """Bounded exponential backoff for transient failures; never retries permanent ones."""
    last: BaseException | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return {"ok": True, "message_id": _raw_send(token, title, body, data), "attempts": attempt}
        except FcmUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            last = exc
            kind = classify_error(exc)
            if kind != "transient" or attempt == MAX_ATTEMPTS:
                return {"ok": False, "attempts": attempt, "error_code": type(exc).__name__,
                        "permanent": kind == "permanent"}
            delay = min(MAX_DELAY, BASE_DELAY * 2 ** (attempt - 1)) * (0.5 + random.random() / 2)
            _sleep(delay)
    return {"ok": False, "attempts": MAX_ATTEMPTS, "error_code": type(last).__name__, "permanent": False}


def send_to_device(
    session: Session, device: DeviceProfile, *, title: str, body: str,
    data: dict[str, str] | None = None, kind: str = "generic", ref_id: str | None = None,
) -> dict[str, Any]:
    """Send one notification, record the attempt, and invalidate dead tokens."""
    now = datetime.now(UTC).replace(tzinfo=None)
    token = decrypt_str(device.fcm_token_encrypted) if device.fcm_token_encrypted else None
    if device.revoked:
        return {"ok": False, "error_code": "device_revoked", "attempts": 0}
    if not token or device.fcm_status == "invalid":
        return {"ok": False, "error_code": "no_valid_token", "attempts": 0}

    try:
        res = send_with_retry(token, title, body, data or {})
    except FcmUnavailable as exc:
        return {"ok": False, "error_code": "fcm_not_configured", "message": str(exc), "attempts": 0}

    session.add(FcmDelivery(
        device_id=device.id, kind=kind, ref_id=ref_id, attempts=res["attempts"],
        status="sent" if res["ok"] else ("invalid_token" if res.get("permanent") else "failed"),
        message_id=res.get("message_id"), error_code=res.get("error_code"), created_at=now,
    ))
    if res["ok"]:
        device.fcm_failure_count = 0
        device.fcm_last_error = None
    else:
        device.fcm_last_error = res.get("error_code")
        device.fcm_failure_count = (device.fcm_failure_count or 0) + 1
        if res.get("permanent"):
            # never keep hammering a dead token
            device.fcm_status = "invalid"
            device.fcm_token_encrypted = None
            device.fcm_token_hash = None
    session.commit()
    return res


def notify_user_devices(user_id: int, *, title: str, body: str, data: dict[str, str],
                        kind: str, ref_id: str | None = None) -> int:
    """Fire-and-forget helper for support events. Own session; never raises."""
    sent = 0
    try:
        with db.session() as s:
            devices = s.execute(
                select(DeviceProfile).where(
                    DeviceProfile.user_id == user_id,
                    DeviceProfile.revoked.is_(False),
                    DeviceProfile.fcm_status == "valid",
                )
            ).scalars().all()
            for d in devices:
                if send_to_device(s, d, title=title, body=body, data=data, kind=kind, ref_id=ref_id).get("ok"):
                    sent += 1
    except Exception:  # noqa: BLE001
        log.exception("notify_user_devices failed")
    return sent


# Minimal payloads: no ticket text. The app fetches details through authenticated APIs.
SUPPORT_EVENTS = {
    "ticket_created": ("Request received", "We received your support request."),
    "admin_reply": ("New reply", "Support replied to your request."),
    "status_changed": ("Request updated", "The status of your request changed."),
    "info_requested": ("More information needed", "Support needs more details."),
}


def notify_support_event(user_id: int, ticket_id: str, event: str) -> int:
    title, body = SUPPORT_EVENTS.get(event, ("Support update", "Your request was updated."))
    return notify_user_devices(
        user_id, title=title, body=body,
        data={"type": "support", "event": event, "ticket_id": ticket_id},
        kind=f"support.{event}", ref_id=ticket_id,
    )
