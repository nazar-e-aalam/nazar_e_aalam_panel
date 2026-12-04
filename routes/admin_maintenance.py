"""Maintenance, reset and seed endpoints. Contract: docs/ADMIN_API.md."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from config import ENV
from database import db
from database.models import User
from dependencies.auth import require_admin, require_permission, require_recent_auth, session_key, user_permissions
from services import audit, maintenance, otp_service, seeding
from services.errors import ApiError

router = APIRouter(prefix="/admin/maintenance", tags=["admin-maintenance"])
seed_router = APIRouter(prefix="/admin/seed", tags=["admin-seed"])


class OpBody(BaseModel):
    operation: str = Field(max_length=60)
    scope: dict[str, Any] = Field(default_factory=dict)


class ExecBody(OpBody):
    otp_id: str = Field(max_length=36)
    otp: str = Field(min_length=4, max_length=12)
    confirm: str = Field(max_length=120)


def _authorize(actor: User, op: maintenance.Op) -> None:
    if op.permission not in user_permissions(actor):
        audit.record("permission.denied", actor=actor, result="denied", severity="warning",
                     resource_type="operation", resource_id=op.id, context={"required_permission": op.permission})
        raise ApiError(403, "permission_denied", "You do not have permission for this operation.",
                       details={"required_permission": op.permission})


@router.get("/operations")
def operations(actor: User = Depends(require_admin)) -> list:
    perms = user_permissions(actor)
    return maintenance.catalog(lambda p: p in perms)


@router.get("/status")
def status(_: User = Depends(require_admin), session: Session = Depends(db.get_db)) -> dict:
    active = maintenance.active_operation(session)
    return {"maintenance_mode": active is not None, "active_operation": active,
            "dev_full_reset_enabled": maintenance._full_dev_gate() is None}


@router.post("/preview")
def preview(body: OpBody, actor: User = Depends(require_recent_auth()), session: Session = Depends(db.get_db)) -> dict:
    op = maintenance.get_op(body.operation)
    _authorize(actor, op)
    out = maintenance.preview(session, op, body.scope)
    audit.record("maintenance.previewed", actor=actor, resource_type="operation", resource_id=op.id)
    return out


@router.post("/otp")
def request_otp(body: OpBody, request: Request, actor: User = Depends(require_recent_auth()),
                session: Session = Depends(db.get_db)) -> dict:
    op = maintenance.get_op(body.operation)
    _authorize(actor, op)
    if (reason := op.gate()):
        raise ApiError(403, "operation_disabled", reason)
    op.tables(body.scope)  # validates scope early
    return otp_service.request_otp(session, actor, session_key=session_key(request), operation=op.id,
                                   scope=body.scope, label=op.label)


@router.post("/execute")
def execute(body: ExecBody, request: Request, actor: User = Depends(require_recent_auth()),
            session: Session = Depends(db.get_db)) -> dict:
    op = maintenance.get_op(body.operation)
    _authorize(actor, op)
    if (reason := op.gate()):
        raise ApiError(403, "operation_disabled", reason)
    if body.confirm.strip() != op.phrase:
        audit.record("maintenance.confirmation_failed", actor=actor, result="denied", resource_type="operation",
                     resource_id=op.id)
        raise ApiError(400, "confirmation_mismatch", f"Type '{op.phrase}' exactly to confirm.")
    pre = maintenance.preview(session, op, body.scope)  # also validates scope
    otp_service.verify_and_consume(session, actor, session_key=session_key(request), operation=op.id,
                                   scope=body.scope, otp_id=body.otp_id, code=body.otp)
    audit.record("maintenance.started", actor=actor, severity="warning", resource_type="operation", resource_id=op.id,
                 context={"scope": body.scope, "rows_before": pre["total_rows"]})
    try:
        summary, ms = maintenance.execute(session, op, body.scope, actor)
    except ApiError as exc:
        audit.record("maintenance.failed", actor=actor, result="failure", severity="warning", resource_type="operation",
                     resource_id=op.id, error_code=exc.code)
        raise
    except Exception as exc:  # noqa: BLE001
        audit.record("maintenance.failed", actor=actor, result="failure", severity="warning", resource_type="operation",
                     resource_id=op.id, error_code=type(exc).__name__)
        raise ApiError(500, "operation_failed", "The operation failed and was rolled back.") from exc
    aid = audit.record("maintenance.completed", actor=actor, severity="critical" if op.destructive else "notice",
                       resource_type="operation", resource_id=op.id, context={"scope": body.scope, "summary": summary, "duration_ms": ms})
    return {"ok": True, "operation": op.id, "summary": summary, "duration_ms": ms, "audit_id": aid, **(
        {"job_id": summary["job_id"]} if "job_id" in summary else {})}


# ----------------------------------------------------------------------- seeding
class SeedBody(BaseModel):
    only: list[str] | None = None
    dry_run: bool = False


@seed_router.get("/datasets")
def datasets(_: User = Depends(require_permission("mysql:seed"))) -> list:
    return seeding.dataset_catalog()


@seed_router.get("/validate")
def validate(_: User = Depends(require_permission("mysql:seed"))) -> dict:
    return seeding.validate()


@seed_router.post("/run")
def run(body: SeedBody, actor: User = Depends(require_permission("mysql:seed"))) -> dict:
    try:
        keys = seeding.normalise_keys(body.only)
    except (KeyError, ValueError) as exc:
        raise ApiError(422, "validation_error", "Unknown dataset.") from exc
    if (ENV.is_production() and not body.dry_run and "admin" in keys):
        raise ApiError(403, "operation_disabled", "The bootstrap administrator cannot be seeded from the panel in production.")
    audit.record("seed.started", actor=actor, resource_type="seed", context={"only": keys, "dry_run": body.dry_run})
    rep = seeding.run_seed(keys, dry_run=body.dry_run)
    rep.pop("generated_admin_password", None)
    audit.record("seed.completed" if rep["ok"] else "seed.failed", actor=actor,
                 result="success" if rep["ok"] else "failure", severity="notice", resource_type="seed",
                 context={k: rep[k] for k in ("dry_run", "created", "updated", "skipped", "failed")})
    return rep
