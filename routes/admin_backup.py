"""Backup administration. Contract: docs/ADMIN_API.md. Bulk delete and restore live in /admin/maintenance (OTP)."""

from __future__ import annotations

import json
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import db
from database.models import BackupRun, User
from dependencies.auth import require_permission
from services import audit, backup_service as bs
from services.errors import ApiError

router = APIRouter(prefix="/admin/backups", tags=["admin-backups"])


def _health(cfg: dict, items: list, runs: list) -> tuple[str, str]:
    if not items and not runs:
        return "empty", "No backups yet."
    last = runs[0] if runs else None
    if last and last.status == "failed":
        return "failing", f"Last backup failed: {(last.error or 'unknown error')[:120]}"
    if not cfg["enabled"]:
        return "disabled", "Automatic backups are switched off."
    ok = [r for r in runs if r.status == "success"]
    if not ok or datetime.utcnow() - ok[0].finished_at > timedelta(days=8):
        return "warning", "No successful backup in the last 8 days."
    return "healthy", "Backups are running on schedule."


@router.get("/overview")
def overview(_: User = Depends(require_permission("backup:read")), session: Session = Depends(db.get_db)) -> dict:
    cfg = bs.get_schedule(session)
    try:
        items, storage_error = bs.list_backups(), None
    except Exception as exc:  # noqa: BLE001
        items, storage_error = [], f"Could not reach backup storage: {type(exc).__name__}"
    runs = session.execute(select(BackupRun).where(BackupRun.kind.in_(("manual", "scheduled", "migration", "pre_restore")))
                           .order_by(BackupRun.started_at.desc()).limit(30)).scalars().all()
    health, reason = _health(cfg, items, runs)
    if storage_error:
        health, reason = "failing", storage_error
    nxt = bs.next_run(cfg)
    last_ok = next((r for r in runs if r.status == "success"), None)
    return {"total": len(items), "total_bytes": sum(i["size_bytes"] for i in items), "latest": items[0] if items else None,
            "last_success_at": last_ok.finished_at.isoformat() if last_ok else None,
            "next_scheduled_at": nxt.isoformat() if nxt else None, "health": health, "health_reason": reason,
            "schedule": cfg, "storage": bs.storage_info(),
            "recent_failures": [bs.run_to_dict(r) for r in runs if r.status == "failed"][:5],
            "runs": [bs.run_to_dict(r) for r in runs]}


@router.get("")
def list_all(_: User = Depends(require_permission("backup:read"))) -> dict:
    try:
        items = bs.list_backups()
    except Exception as exc:  # noqa: BLE001
        raise ApiError(502, "storage_unavailable", "Backup storage is not reachable.", retryable=True) from exc
    return {"items": items, "count": len(items), "total_bytes": sum(i["size_bytes"] for i in items)}


class CreateBody(BaseModel):
    kind: str = "manual"


@router.post("")
def create(body: CreateBody, actor: User = Depends(require_permission("backup:write"))) -> dict:
    if body.kind != "manual":
        raise ApiError(422, "validation_error", "Only manual backups can be started here.")
    audit.record("backup.requested", actor=actor, resource_type="backup", context={"kind": "manual"})
    return {"job_id": bs.start_backup("manual", f"admin:{actor.email}")}


@router.post("/migration-export")
def migration_export(actor: User = Depends(require_permission("backup:write"))) -> dict:
    audit.record("backup.migration_export_requested", actor=actor, resource_type="backup", severity="notice")
    return {"job_id": bs.start_backup("migration", f"admin:{actor.email}")}


@router.get("/jobs/{job_id}")
def job(job_id: int, _: User = Depends(require_permission("backup:read"))) -> dict:
    return bs.job_status(job_id)


@router.get("/migration-checklist")
def checklist(_: User = Depends(require_permission("backup:read"))) -> dict:
    return {"markdown": bs.MIGRATION_CHECKLIST}


class ScheduleBody(BaseModel):
    enabled: bool
    weekday: int = Field(ge=0, le=6)
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    retention_count: int | None = Field(default=None, ge=1, le=100)


@router.put("/schedule")
def schedule(body: ScheduleBody, actor: User = Depends(require_permission("backup:write")),
             session: Session = Depends(db.get_db)) -> dict:
    before = bs.get_schedule(session)
    cfg = bs.set_schedule(session, body.enabled, body.weekday, body.hour, body.minute, body.retention_count)
    audit.record("backup.schedule_changed", actor=actor, resource_type="backup", changes=audit.diff(before, cfg))
    nxt = bs.next_run(cfg)
    return {**cfg, "next_scheduled_at": nxt.isoformat() if nxt else None}


@router.post("/upload")
def upload(file: UploadFile = File(...), actor: User = Depends(require_permission("backup:restore"))) -> dict:
    uid = bs.save_upload(file.file)
    manifest, problems = bs.inspect_upload(uid)
    audit.record("backup.uploaded", actor=actor, resource_type="backup", resource_id=uid, severity="notice",
                 context={"valid": manifest is not None and not problems, "name": (file.filename or "")[:120]})
    return {"upload_id": uid, "filename": (file.filename or "upload")[:120], "valid": manifest is not None and not problems,
            "manifest": manifest, "problems": problems}


class PreviewBody(BaseModel):
    filename: str | None = None
    upload_id: str | None = None


@router.post("/restore/preview")
def restore_preview(body: PreviewBody, _: User = Depends(require_permission("backup:restore")),
                    session: Session = Depends(db.get_db)) -> dict:
    if bool(body.filename) == bool(body.upload_id):
        raise ApiError(422, "validation_error", "Provide exactly one of filename or upload_id.")
    tmp = Path(tempfile.mkdtemp(prefix="nea-prev-"))
    work = None
    try:
        if body.upload_id:
            src = bs.upload_path(body.upload_id)
        else:
            src = tmp / "src"
            bs.get_file(bs.check_name(body.filename), src)
        manifest, _files, work = bs.read_archive(src)
        return bs.restore_preview(session, manifest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if work:
            shutil.rmtree(work, ignore_errors=True)


def _manifest_of(name: str) -> dict:
    tmp, work = Path(tempfile.mkdtemp(prefix="nea-man-")), None
    try:
        src = tmp / "src"
        bs.get_file(bs.check_name(name), src)
        manifest, _f, work = bs.read_archive(src)
        return manifest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if work:
            shutil.rmtree(work, ignore_errors=True)


@router.get("/{filename}/manifest")
def manifest(filename: str, _: User = Depends(require_permission("backup:read"))) -> dict:
    return _manifest_of(filename)


@router.post("/{filename}/verify")
def verify(filename: str, actor: User = Depends(require_permission("backup:read"))) -> dict:
    checks = bs.verify(bs.check_name(filename))
    ok = all(c["ok"] for c in checks)
    audit.record("backup.verified", actor=actor, resource_type="backup", resource_id=filename,
                 result="success" if ok else "failure")
    return {"ok": ok, "checks": checks}


@router.get("/{filename}/download")
def download(filename: str, tasks: BackgroundTasks, actor: User = Depends(require_permission("backup:download"))):
    bs.check_name(filename)
    tmp = Path(tempfile.mkdtemp(prefix="nea-dl-"))
    bs.get_file(filename, tmp / filename)
    tasks.add_task(shutil.rmtree, tmp, True)
    audit.record("backup.downloaded", actor=actor, resource_type="backup", resource_id=filename, severity="notice")
    return FileResponse(tmp / filename, media_type="application/octet-stream", filename=filename)


class DeleteBody(BaseModel):
    confirm: str


@router.delete("/{filename}")
def delete(filename: str, body: DeleteBody, actor: User = Depends(require_permission("backup:delete")),
           session: Session = Depends(db.get_db)) -> dict:
    bs.check_name(filename)
    if body.confirm != filename:
        raise ApiError(400, "confirmation_mismatch", "Type the exact filename to confirm.")
    bs.delete_backups(session, [filename])
    audit.record("backup.deleted", actor=actor, resource_type="backup", resource_id=filename, severity="warning")
    return {"ok": True}
