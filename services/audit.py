"""Persistent administrative audit trail (append-only on MySQL via triggers)."""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from config import ENV
from services.netutil import client_ip_var, request_id_var, user_agent_var

log = logging.getLogger(__name__)

SENSITIVE_KEY = re.compile(
    r"(pass(word)?|pwd|secret|otp|^code$|token|authorization|cookie|private|credential|api[_-]?key|hash|signature)",
    re.I,
)
JWT_LIKE = re.compile(r"^eyJ[\w-]+\.[\w-]+\.[\w-]*$")
MAX_STR = 300
MAX_ITEMS = 60

SEVERITIES = ("info", "notice", "warning", "critical")
RESULTS = ("success", "failure", "denied")


def mask(value: str) -> str:
    return f"{value[:6]}…{value[-4:]}" if len(value) > 14 else "…"


def sanitize(obj: Any, _key: str = "", _depth: int = 0) -> Any:
    """Remove secrets; mask FCM tokens; truncate; bound depth/size."""
    if _depth > 5:
        return "[truncated]"
    if isinstance(obj, dict):
        out = {}
        for i, (k, v) in enumerate(obj.items()):
            if i >= MAX_ITEMS:
                out["…"] = f"{len(obj) - MAX_ITEMS} more"
                break
            out[str(k)] = sanitize(v, str(k), _depth + 1)
        return out
    if isinstance(obj, (list, tuple, set)):
        seq = list(obj)
        res = [sanitize(v, _key, _depth + 1) for v in seq[:MAX_ITEMS]]
        if len(seq) > MAX_ITEMS:
            res.append(f"… {len(seq) - MAX_ITEMS} more")
        return res
    if isinstance(obj, (bytes, bytearray)):
        return f"[{len(obj)} bytes]"
    if isinstance(obj, datetime):
        return obj.isoformat()
    if _key and SENSITIVE_KEY.search(_key):
        if "fcm" in _key.lower() and isinstance(obj, str):
            return mask(obj)
        return "[redacted]" if obj not in (None, "", False) else obj
    if isinstance(obj, str):
        if JWT_LIKE.match(obj):
            return "[redacted-jwt]"
        return obj if len(obj) <= MAX_STR else obj[:MAX_STR] + "…"
    if isinstance(obj, (int, float, bool)) or obj is None:
        return obj
    return str(obj)[:MAX_STR]


def diff(before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, Any] | None:
    """Sanitized {field: {from, to}} of changed fields only."""
    before, after = before or {}, after or {}
    changed = {}
    for k in sorted(set(before) | set(after)):
        if before.get(k) != after.get(k):
            changed[k] = {"from": sanitize(before.get(k), k), "to": sanitize(after.get(k), k)}
    return changed or None


def record(
    action: str,
    *,
    actor: Any | None = None,
    actor_type: str | None = None,
    actor_label: str | None = None,
    resource_type: str | None = None,
    resource_id: Any = None,
    result: str = "success",
    severity: str = "info",
    context: dict[str, Any] | None = None,
    changes: dict[str, Any] | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    session: Any | None = None,
) -> str | None:
    """Write one audit row in its OWN transaction (so failed/rolled-back operations are still
    logged). Never raises into the caller; failures are logged loudly."""
    from database import db
    from database.models import AuditLog

    try:
        actor_id = getattr(actor, "id", None) if actor is not None and not isinstance(actor, (int, str)) else (
            actor if isinstance(actor, int) else None)
        if actor_label is None and actor is not None and hasattr(actor, "email"):
            actor_label = actor.email
        row = AuditLog(
            id=str(uuid.uuid4()),
            created_at=datetime.now(UTC).replace(tzinfo=None),
            actor_id=actor_id,
            actor_type=actor_type or ("admin" if actor_id else "system"),
            actor_label=(actor_label or "")[:255] or None,
            action=action[:80],
            resource_type=resource_type,
            resource_id=None if resource_id is None else str(resource_id)[:120],
            request_id=request_id_var.get(),
            ip_address=client_ip_var.get(),
            user_agent=(user_agent_var.get() or "")[:255] or None,
            result=result if result in RESULTS else "failure",
            severity=severity if severity in SEVERITIES else "info",
            context=sanitize(context) if context else None,
            changes=sanitize(changes) if changes else None,
            error_code=error_code,
            error_message=(error_message or "")[:255] or None,
        )
        with db.session() as s:
            s.add(row)
        return row.id
    except Exception:  # noqa: BLE001 - audit must not break the request, but must be loud
        log.exception("AUDIT WRITE FAILED action=%s", action)
        return None


TRIGGER_SQL = [
    "DROP TRIGGER IF EXISTS audit_logs_no_update",
    "DROP TRIGGER IF EXISTS audit_logs_no_delete",
    """CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs FOR EACH ROW
       SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'audit_logs is append-only'""",
    """CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs FOR EACH ROW
       BEGIN
         IF COALESCE(@audit_purge_allowed, 0) <> 1 THEN
           SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'audit_logs is append-only';
         END IF;
       END""",
]


def install_append_only_triggers(engine) -> bool:
    """MySQL only. Returns False (and logs) if the DB user lacks TRIGGER privilege."""
    from sqlalchemy import text

    if engine.dialect.name != "mysql":
        return False
    try:
        with engine.begin() as c:
            for stmt in TRIGGER_SQL:
                c.execute(text(stmt))
        return True
    except Exception:  # noqa: BLE001
        log.exception("could not install audit append-only triggers (needs TRIGGER privilege)")
        return False


def purge_expired(session) -> int:
    """Retention purge — the ONLY sanctioned delete path (sets the trigger bypass variable)."""
    from datetime import timedelta

    from sqlalchemy import delete, text

    from database.models import AuditLog

    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=ENV.AUDIT_RETENTION_DAYS)
    if session.bind.dialect.name == "mysql":
        session.execute(text("SET @audit_purge_allowed = 1"))
    try:
        n = session.execute(delete(AuditLog).where(AuditLog.created_at < cutoff)).rowcount or 0
    finally:
        if session.bind.dialect.name == "mysql":
            session.execute(text("SET @audit_purge_allowed = 0"))
    return n
