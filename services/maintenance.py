"""Destructive maintenance operations: registry, previews, locks and execution.

Every operation is explicit and scoped. Routine cleanup NEVER touches registered devices,
administrators, roles/permissions, content or audit logs (see PRESERVED).
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import ENV
from database import Base
from database.models import DestructiveOtp, IntegrityChallenge, OperationLock, OtpChallenge, RefreshToken
from services.errors import ApiError

log = logging.getLogger(__name__)

PRESERVED = ["users", "roles", "permissions", "permission_role", "device_profiles", "audit_logs",
             "settings", "dhikrs", "masnoon_duas", "dua_categories", "reciters", "reciter_suras", "chapters", "duas"]
SUPPORT_TABLES = ["support_attachments", "support_messages", "support_ticket_diagnostics", "support_notifications",
                  "support_tickets"]
CRASH_TABLES = ["support_crash_diagnostics", "support_crash_events", "support_crash_groups"]
CONTENT_TABLES = {  # tables reset.content may clear (children first)
    "dhikr_submissions": 0, "dhikr_campaigns": 1, "masnoon_duas": 2, "dua_categories": 3, "dhikrs": 4,
    "reciter_suras": 5, "bulk_sura_imports": 6, "reciters": 7, "wall_papers": 8, "sifat_names": 9,
    "prayer_times": 10, "mosque_cache": 11, "location_cache": 12, "prayer_time_cache": 13,
}
BACKUP_MAX_AGE_HOURS = 24
LOCK_NAME = "maintenance"


@dataclass
class Op:
    id: str
    label: str
    description: str
    group: str
    permission: str
    tables: Callable[[dict], list[str]] = lambda scope: []
    run: Callable[[Session, dict, Any], dict] | None = None
    destructive: bool = True
    requires_backup: bool = False
    phrase: str = ""
    scope_schema: dict | None = None
    gate: Callable[[], str | None] = lambda: None  # returns disabled reason


# -------------------------------------------------------------------- primitives
def _exists(session: Session, table: str) -> bool:
    return table in Base.metadata.tables and Base.metadata.tables[table].name in _present(session)


def _present(session: Session) -> set[str]:
    from sqlalchemy import inspect
    return set(inspect(session.bind).get_table_names())


def count_rows(session: Session, tables: list[str]) -> list[dict]:
    have, out = _present(session), []
    for t in tables:
        if t in Base.metadata.tables and t in have:
            out.append({"table": t, "rows": int(session.scalar(select(func.count()).select_from(Base.metadata.tables[t])) or 0)})
    return out


def delete_tables(session: Session, tables: list[str]) -> dict[str, int]:
    have, res = _present(session), {}
    for t in tables:  # caller passes children first
        if t in Base.metadata.tables and t in have:
            res[t] = session.execute(delete(Base.metadata.tables[t])).rowcount or 0
    return res


def _now() -> datetime:
    return datetime.utcnow()


# ------------------------------------------------------------------------ locks
def acquire_lock(session: Session, owner: str, ttl_seconds: int = 1800) -> None:
    now = _now()
    session.execute(delete(OperationLock).where(OperationLock.name == LOCK_NAME, OperationLock.expires_at < now))
    session.commit()
    try:
        session.add(OperationLock(name=LOCK_NAME, owner=owner, acquired_at=now,
                                  expires_at=now + timedelta(seconds=ttl_seconds)))
        session.commit()
    except IntegrityError:
        session.rollback()
        raise ApiError(409, "operation_in_progress",
                       "Another maintenance operation is running. Try again when it finishes.", retryable=True)


def release_lock(session: Session, owner: str) -> None:
    try:
        session.execute(delete(OperationLock).where(OperationLock.name == LOCK_NAME, OperationLock.owner == owner))
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        log.exception("could not release maintenance lock")


def active_operation(session: Session) -> dict | None:
    row = session.execute(select(OperationLock).where(OperationLock.name == LOCK_NAME,
                                                      OperationLock.expires_at > _now())).scalar_one_or_none()
    return {"owner": row.owner, "since": row.acquired_at.isoformat()} if row else None


# ------------------------------------------------------------------ operations
def _cleanup(tables: list[str]):
    def run(session: Session, scope: dict, actor: Any) -> dict:
        return {"deleted": delete_tables(session, tables)}
    return run


def _expired_otps(session, scope, actor):
    now = _now()
    a = session.execute(delete(DestructiveOtp).where((DestructiveOtp.expires_at < now) | DestructiveOtp.consumed_at.is_not(None))).rowcount
    b = session.execute(delete(OtpChallenge).where(OtpChallenge.expires_at < now)).rowcount
    c = session.execute(delete(IntegrityChallenge).where(IntegrityChallenge.expires_at < now)).rowcount
    return {"deleted": {"destructive_otps": a or 0, "otp_challenges": b or 0, "integrity_challenges": c or 0}}


def _expired_sessions(session, scope, actor):
    now = _now()
    n = session.execute(delete(RefreshToken).where(
        (RefreshToken.expires_at < now) | ((RefreshToken.revoked.is_(True)) & (RefreshToken.revoked_at < now - timedelta(days=30))))).rowcount
    return {"deleted": {"refresh_tokens": n or 0}}


def _temp(session, scope, actor):
    from services import backup_service
    return {"deleted": {"temp_files": backup_service.cleanup_temp()}}


def _reset_content(session, scope, actor):
    return {"deleted": delete_tables(session, _content_tables(scope))}


def _content_tables(scope: dict) -> list[str]:
    want = scope.get("tables")
    if not isinstance(want, list) or not want:
        raise ApiError(422, "validation_error", "Choose at least one content table.")
    bad = [t for t in want if t not in CONTENT_TABLES]
    if bad:
        raise ApiError(422, "validation_error", f"Table '{str(bad[0])[:40]}' cannot be reset here.")
    return sorted(set(want), key=lambda t: CONTENT_TABLES[t])


def _full_dev_gate() -> str | None:
    if ENV.is_production():
        return "Disabled in production."
    if not ENV.ENABLE_DEV_FULL_RESET:
        return "Set ENABLE_DEV_FULL_RESET=true to enable (development only)."
    return None


def _full_dev(session, scope, actor):
    if _full_dev_gate():
        raise ApiError(403, "operation_disabled", _full_dev_gate())
    keep = {"users", "roles", "permissions", "permission_role", "audit_logs", "backup_runs", "operation_locks",
            "destructive_otps", "refresh_tokens", "profiles"}
    ordered = [t for t in reversed(Base.metadata.sorted_tables) if t.name not in keep]
    have, res = _present(session), {}
    for t in ordered:
        if t.name in have:
            res[t.name] = session.execute(delete(t)).rowcount or 0
    return {"deleted": res, "kept": sorted(keep)}


def _backup_files(scope: dict) -> list[str]:
    names = scope.get("filenames")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise ApiError(422, "validation_error", "Choose at least one backup.")
    return names


def _bk_delete_selected(session, scope, actor):
    from services import backup_service
    return {"deleted_backups": backup_service.delete_backups(session, _backup_files(scope))}


def _bk_delete_expired(session, scope, actor):
    from services import backup_service
    return {"deleted_backups": backup_service.delete_expired(session)}


def _bk_delete_all(session, scope, actor):
    from services import backup_service
    return {"deleted_backups": backup_service.delete_all(session)}


def _bk_restore(session, scope, actor):
    from services import backup_service
    return {"job_id": backup_service.start_restore(scope, actor_id=getattr(actor, "id", None))}


def _reseed(session, scope, actor):
    from services import seeding
    session.commit()
    keys = seeding.reseed_keys()
    tables = [t for t in ("masnoon_duas", "dua_categories", "dhikrs") if t in _present(session)]
    deleted = delete_tables(session, tables)
    session.commit()
    rep = seeding.run_seed(keys, overwrite=True)
    rep.pop("generated_admin_password", None)
    return {"deleted": deleted, "seed": {k: rep[k] for k in ("ok", "created", "updated", "skipped", "failed")}}


def _registry() -> dict[str, Op]:
    ops = [
        Op("cleanup.support_tickets", "Delete all support tickets",
           "Tickets with their messages, attachments, diagnostics and notifications. GitHub issues are not touched.",
           "Support & crashes", "support:delete", lambda s: SUPPORT_TABLES, _cleanup(SUPPORT_TABLES),
           phrase="DELETE ALL TICKETS"),
        Op("cleanup.crashes", "Delete all crash reports", "Crash groups, events and diagnostics.",
           "Support & crashes", "crashes:delete", lambda s: CRASH_TABLES, _cleanup(CRASH_TABLES),
           phrase="DELETE ALL CRASHES"),
        Op("cleanup.support_notifications", "Delete support notifications", "In-app notifications only.",
           "Support & crashes", "support:delete", lambda s: ["support_notifications"],
           _cleanup(["support_notifications"]), phrase="DELETE NOTIFICATIONS"),
        Op("cleanup.support_and_crash", "Delete all support data and crashes", "Everything in the two groups above.",
           "Support & crashes", "support:delete", lambda s: SUPPORT_TABLES + CRASH_TABLES,
           _cleanup(SUPPORT_TABLES + CRASH_TABLES), phrase="DELETE SUPPORT AND CRASH DATA"),
        Op("cleanup.expired_otps", "Purge expired codes", "Expired or used OTPs and attestation challenges.",
           "Housekeeping", "mysql:maintenance", lambda s: ["destructive_otps", "otp_challenges", "integrity_challenges"],
           _expired_otps, destructive=False, phrase="PURGE CODES"),
        Op("cleanup.expired_sessions", "Purge expired sessions", "Expired and long-revoked refresh tokens.",
           "Housekeeping", "mysql:maintenance", lambda s: ["refresh_tokens"], _expired_sessions,
           destructive=False, phrase="PURGE SESSIONS"),
        Op("cleanup.temp", "Clear temporary files", "Leftover backup/restore scratch files.",
           "Housekeeping", "mysql:maintenance", run=_temp, destructive=False, phrase="CLEAR TEMP"),
        Op("reset.content", "Reset selected content tables", "Empties the chosen content tables. Reseed afterwards.",
           "Reset", "mysql:reset", lambda s: _content_tables(s), _reset_content, requires_backup=True,
           phrase="RESET CONTENT", scope_schema={"tables": sorted(CONTENT_TABLES, key=CONTENT_TABLES.get)}),
        Op("reset.full_dev", "Full development reset",
           "Empties every table except administrators, roles, permissions, audit and backups. Development only.",
           "Reset", "mysql:reset", lambda s: [t.name for t in reversed(Base.metadata.sorted_tables)
                                              if t.name not in ("users", "roles", "permissions", "permission_role",
                                                                "audit_logs", "backup_runs", "operation_locks",
                                                                "destructive_otps", "refresh_tokens", "profiles")],
           _full_dev, requires_backup=True, phrase="RESET DEVELOPMENT DATABASE", gate=_full_dev_gate),
        Op("seed.reset_and_reseed", "Reset and reseed built-in content",
           "Clears dhikr and masnoon dua tables and reloads them from the bundled datasets.",
           "Reset", "mysql:seed", lambda s: ["masnoon_duas", "dua_categories", "dhikrs"], _reseed,
           requires_backup=True, phrase="RESET AND RESEED"),
        Op("backup.delete_selected", "Delete selected backups", "Removes the chosen backup archives.", "Backups",
           "backup:delete", run=_bk_delete_selected, phrase="DELETE BACKUPS", scope_schema={"filenames": []}),
        Op("backup.delete_expired", "Delete expired backups", "Applies the retention count.", "Backups",
           "backup:delete", run=_bk_delete_expired, phrase="DELETE EXPIRED BACKUPS"),
        Op("backup.delete_all", "Delete ALL backups", "Removes every backup archive in the backup prefix.", "Backups",
           "backup:delete", run=_bk_delete_all, phrase="DELETE ALL BACKUPS"),
        Op("backup.restore", "Restore a backup", "Replaces database contents with the backup. A safety backup is "
           "taken first.", "Backups", "backup:restore", run=_bk_restore, requires_backup=False, phrase="RESTORE DATABASE",
           scope_schema={"filename": "", "upload_id": ""}),
    ]
    return {o.id: o for o in ops}


def get_op(op_id: str) -> Op:
    op = _registry().get(op_id)
    if op is None:
        raise ApiError(404, "unknown_operation", "Unknown operation.")
    return op


def catalog(has_perm: Callable[[str], bool]) -> list[dict]:
    out = []
    for o in _registry().values():
        if not has_perm(o.permission):
            continue
        reason = o.gate()
        out.append({"id": o.id, "label": o.label, "description": o.description, "group": o.group,
                    "permission": o.permission, "destructive": o.destructive, "requires_otp": True,
                    "requires_backup": o.requires_backup, "enabled": reason is None, "disabled_reason": reason,
                    "scope_schema": o.scope_schema})
    return out


def backup_state() -> dict:
    from services import backup_service
    latest = backup_service.latest_ok()
    age = None if not latest else round((_now() - latest["finished_at"]).total_seconds() / 3600, 1)
    return {"ok": age is not None and age <= BACKUP_MAX_AGE_HOURS,
            "latest_at": latest["finished_at"].isoformat() if latest else None, "age_hours": age,
            "required_max_age_hours": BACKUP_MAX_AGE_HOURS}


def preview(session: Session, op: Op, scope: dict) -> dict:
    reason = op.gate()
    if reason:
        raise ApiError(403, "operation_disabled", reason)
    tables = count_rows(session, op.tables(scope))
    warnings = []
    if op.id == "backup.restore":
        warnings.append("The database is replaced by the backup contents. Changes made after the backup are lost.")
    if op.id.startswith("cleanup.support") or op.id == "cleanup.crashes":
        warnings.append("Deleting tickets does not close GitHub issues; use the per-ticket delete to do both.")
    if op.id.startswith("reset") or op.id.startswith("seed"):
        warnings.append("This cannot be undone except by restoring a backup.")
    return {"operation": op.id, "label": op.label, "tables": tables, "total_rows": sum(t["rows"] for t in tables),
            "warnings": warnings, "confirm_phrase": op.phrase, "requires_otp": True,
            "requires_backup": op.requires_backup, "backup": backup_state(),
            "preserved": [t for t in PRESERVED if t not in {x["table"] for x in tables}]}


def execute(session: Session, op: Op, scope: dict, actor: Any) -> tuple[dict, int]:
    """Runs under the maintenance lock; returns (summary, duration_ms). Caller audits."""
    owner = f"{op.id}:{uuid.uuid4().hex[:8]}"
    acquire_lock(session, owner)
    t0 = time.time()
    try:
        if op.requires_backup and not backup_state()["ok"]:
            raise ApiError(409, "backup_required",
                           f"Create a backup first (none newer than {BACKUP_MAX_AGE_HOURS}h).")
        session.execute(text("SET FOREIGN_KEY_CHECKS=0")) if session.bind.dialect.name == "mysql" and op.id == "reset.full_dev" else None
        try:
            summary = op.run(session, scope, actor)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            if session.bind.dialect.name == "mysql" and op.id == "reset.full_dev":
                session.execute(text("SET FOREIGN_KEY_CHECKS=1"))
                session.commit()
        return summary, int((time.time() - t0) * 1000)
    finally:
        release_lock(session, owner)
