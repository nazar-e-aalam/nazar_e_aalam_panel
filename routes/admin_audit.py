"""Read-only audit log API. There is intentionally no update or delete endpoint."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.orm import Session

from database import db
from database.models import AuditLog, User
from dependencies.auth import require_permission
from services import audit
from services.errors import ApiError

router = APIRouter(prefix="/admin/audit", tags=["admin-audit"])

MAX_EXPORT = 20000


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def _ser(a: AuditLog) -> dict[str, Any]:
    return {
        "id": a.id, "created_at": _iso(a.created_at), "actor_id": a.actor_id, "actor_type": a.actor_type,
        "actor_label": a.actor_label, "action": a.action, "resource_type": a.resource_type,
        "resource_id": a.resource_id, "request_id": a.request_id, "ip_address": a.ip_address,
        "user_agent": a.user_agent, "result": a.result, "severity": a.severity, "context": a.context,
        "changes": a.changes, "error_code": a.error_code, "error_message": a.error_message,
    }


def _conds(search, actor_id, actor_type, action, severity, result, resource_type, resource_id, date_from, date_to):
    c = []
    if search:
        like = f"%{search.strip()}%"
        c.append(or_(AuditLog.action.ilike(like), AuditLog.actor_label.ilike(like),
                     AuditLog.resource_id.ilike(like), AuditLog.resource_type.ilike(like),
                     AuditLog.ip_address.ilike(like), AuditLog.request_id.ilike(like),
                     AuditLog.error_message.ilike(like)))
    if actor_id is not None:
        c.append(AuditLog.actor_id == actor_id)
    if actor_type:
        c.append(AuditLog.actor_type == actor_type)
    if action:
        c.append(AuditLog.action.like(action[:-1].replace("%", "") + "%") if action.endswith("*")
                 else AuditLog.action == action)
    if severity:
        c.append(AuditLog.severity == severity)
    if result:
        c.append(AuditLog.result == result)
    if resource_type:
        c.append(AuditLog.resource_type == resource_type)
    if resource_id:
        c.append(AuditLog.resource_id == resource_id)
    if date_from:
        c.append(AuditLog.created_at >= date_from.replace(tzinfo=None))
    if date_to:
        c.append(AuditLog.created_at <= date_to.replace(tzinfo=None))
    return and_(*c) if c else True


FILTER_PARAMS = dict(
    search=Query(None, max_length=120), actor_id=Query(None), actor_type=Query(None, max_length=16),
    action=Query(None, max_length=80), severity=Query(None, pattern="^(info|notice|warning|critical)$"),
    result=Query(None, pattern="^(success|failure|denied)$"), resource_type=Query(None, max_length=60),
    resource_id=Query(None, max_length=120), date_from=Query(None), date_to=Query(None),
)


@router.get("")
def list_events(
    _: User = Depends(require_permission("audit:read")), session: Session = Depends(db.get_db),
    skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
    search: str | None = FILTER_PARAMS["search"], actor_id: int | None = FILTER_PARAMS["actor_id"],
    actor_type: str | None = FILTER_PARAMS["actor_type"], action: str | None = FILTER_PARAMS["action"],
    severity: str | None = FILTER_PARAMS["severity"], result: str | None = FILTER_PARAMS["result"],
    resource_type: str | None = FILTER_PARAMS["resource_type"], resource_id: str | None = FILTER_PARAMS["resource_id"],
    date_from: datetime | None = FILTER_PARAMS["date_from"], date_to: datetime | None = FILTER_PARAMS["date_to"],
) -> dict:
    where = _conds(search, actor_id, actor_type, action, severity, result, resource_type, resource_id, date_from, date_to)
    total = int(session.scalar(select(func.count()).select_from(AuditLog).where(where)) or 0)
    rows = session.execute(select(AuditLog).where(where).order_by(desc(AuditLog.created_at), desc(AuditLog.id))
                           .offset(skip).limit(limit)).scalars().all()
    return {"items": [_ser(r) for r in rows], "total": total, "skip": skip, "limit": limit}


@router.get("/filters")
def filters(_: User = Depends(require_permission("audit:read")), session: Session = Depends(db.get_db)) -> dict:
    actions = [a for (a,) in session.execute(select(AuditLog.action).distinct().order_by(AuditLog.action)).all()]
    rtypes = [a for (a,) in session.execute(select(AuditLog.resource_type).where(AuditLog.resource_type.is_not(None))
                                            .distinct().order_by(AuditLog.resource_type)).all()]
    actors = session.execute(select(AuditLog.actor_id, func.max(AuditLog.actor_label)).where(AuditLog.actor_id.is_not(None))
                             .group_by(AuditLog.actor_id)).all()
    return {"actions": actions, "resource_types": rtypes,
            "actors": [{"id": i, "label": label or f"#{i}"} for i, label in actors]}


@router.get("/export")
def export(
    format: Literal["csv", "json"] = "csv",
    user: User = Depends(require_permission("audit:export")), session: Session = Depends(db.get_db),
    search: str | None = FILTER_PARAMS["search"], actor_id: int | None = FILTER_PARAMS["actor_id"],
    actor_type: str | None = FILTER_PARAMS["actor_type"], action: str | None = FILTER_PARAMS["action"],
    severity: str | None = FILTER_PARAMS["severity"], result: str | None = FILTER_PARAMS["result"],
    resource_type: str | None = FILTER_PARAMS["resource_type"], resource_id: str | None = FILTER_PARAMS["resource_id"],
    date_from: datetime | None = FILTER_PARAMS["date_from"], date_to: datetime | None = FILTER_PARAMS["date_to"],
) -> Response:
    where = _conds(search, actor_id, actor_type, action, severity, result, resource_type, resource_id, date_from, date_to)
    rows = session.execute(select(AuditLog).where(where).order_by(desc(AuditLog.created_at)).limit(MAX_EXPORT)).scalars().all()
    items = [_ser(r) for r in rows]
    audit.record("audit.exported", actor=user, resource_type="audit_log", severity="notice",
                 context={"format": format, "rows": len(items), "truncated": len(items) >= MAX_EXPORT})
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    if format == "json":
        body, mime = json.dumps(items, indent=2, ensure_ascii=False), "application/json"
    else:
        buf = io.StringIO()
        cols = ["created_at", "severity", "result", "action", "actor_label", "actor_type", "resource_type",
                "resource_id", "ip_address", "request_id", "error_code", "error_message", "context", "changes"]
        w = csv.writer(buf)
        w.writerow(cols)
        for it in items:
            w.writerow([_csv_safe(json.dumps(it[c], ensure_ascii=False) if isinstance(it[c], (dict, list)) else it[c])
                        for c in cols])
        body, mime = buf.getvalue(), "text/csv"
    return Response(body, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="audit-{stamp}.{format}"'})


def _csv_safe(v: Any) -> Any:
    """Neutralise spreadsheet formula injection."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return "" if v is None else v


@router.get("/{event_id}")
def get_event(event_id: str, _: User = Depends(require_permission("audit:read")),
              session: Session = Depends(db.get_db)) -> dict:
    row = session.get(AuditLog, event_id)
    if row is None:
        raise ApiError(404, "audit_not_found", "Audit event not found.")
    return _ser(row)
