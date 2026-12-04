"""Deletion of support tickets and crash reports (admin). Contract: docs/ADMIN_API.md.

Deleting NEVER touches devices, administrators, roles, content or audit logs. GitHub issues are only
closed (never deleted) and only when the admin opts in; failures are reported per issue so they can
be retried from the Issues page.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from database import db
from database.models import User
from database.support import Crash, CrashDiagnostic, CrashEvent, Ticket
from dependencies.auth import require_permission
from services import audit
from services.errors import ApiError

router = APIRouter(tags=["Support cleanup"])


def _close_github(numbers: list[int]) -> dict:
    out: dict = {"closed": [], "failed": []}
    if not numbers:
        return out
    from routes.support import gh  # lazy: avoids import cycle
    from services import github_reporter
    for n in sorted(set(numbers)):
        try:
            gh("PATCH", f"/issues/{n}", json={"state": "closed", "state_reason": "not_planned"})
            out["closed"].append(n)
        except Exception as exc:  # noqa: BLE001
            detail = getattr(exc, "detail", None) or type(exc).__name__
            out["failed"].append({"number": n, "error": str(detail)[:200]})
    try:
        github_reporter.invalidate_issue_caches()
    except Exception:  # noqa: BLE001
        pass
    return out


def _delete_tickets(s: Session, tickets: list[Ticket], close_github: bool, actor: User, action: str) -> dict:
    ids = [t.id for t in tickets]
    gh = _close_github([t.github_number for t in tickets if t.github_number]) if close_github else {"closed": [], "failed": []}
    for i in range(0, len(ids), 200):  # ON DELETE CASCADE removes messages/attachments/diagnostics/notifications
        s.execute(delete(Ticket).where(Ticket.id.in_(ids[i:i + 200])))
    s.commit()
    audit.record(action, actor=actor, resource_type="support_ticket", severity="warning",
                 resource_id=ids[0] if len(ids) == 1 else None,
                 context={"count": len(ids), "github_closed": gh["closed"], "github_failed": len(gh["failed"])})
    return {"deleted": len(ids), "github": gh}


@router.delete("/admin/support/tickets/{id}")
def delete_ticket(id: str, close_github: bool = Query(False), actor: User = Depends(require_permission("support:delete")),
                  s: Session = Depends(db.get_db)) -> dict:
    t = s.get(Ticket, id)
    if t is None:
        raise ApiError(404, "ticket_not_found", "Ticket not found.")
    return _delete_tickets(s, [t], close_github, actor, "support.ticket_deleted")


class BulkTickets(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=200)
    close_github: bool = False


@router.post("/admin/support/tickets/bulk-delete")
def bulk_delete(body: BulkTickets, actor: User = Depends(require_permission("support:delete")),
                s: Session = Depends(db.get_db)) -> dict:
    tickets = list(s.scalars(select(Ticket).where(Ticket.id.in_(set(body.ids)))))
    if not tickets:
        raise ApiError(404, "ticket_not_found", "No matching tickets.")
    return _delete_tickets(s, tickets, body.close_github, actor, "support.tickets_bulk_deleted")


class ClosedBody(BaseModel):
    close_github: bool = False


@router.post("/admin/support/tickets/delete-closed")
def delete_closed(body: ClosedBody, actor: User = Depends(require_permission("support:delete")),
                  s: Session = Depends(db.get_db)) -> dict:
    tickets = list(s.scalars(select(Ticket).where(Ticket.status.in_(("closed", "resolved")))))
    if not tickets:
        return {"deleted": 0, "github": {"closed": [], "failed": []}}
    return _delete_tickets(s, tickets, body.close_github, actor, "support.closed_tickets_deleted")


# --------------------------------------------------------------------------- crashes
def _drop_groups(s: Session, group_ids: list[str]) -> int:
    ev = list(s.scalars(select(CrashDiagnostic.event_id).where(CrashDiagnostic.group_id.in_(group_ids))))
    for i in range(0, len(ev), 500):
        s.execute(delete(CrashEvent).where(CrashEvent.id.in_(ev[i:i + 500])))
    s.execute(delete(CrashDiagnostic).where(CrashDiagnostic.group_id.in_(group_ids)))
    return s.execute(delete(Crash).where(Crash.id.in_(group_ids))).rowcount or 0


@router.delete("/admin/support/crashes/{group_id}")
def delete_group(group_id: str, actor: User = Depends(require_permission("crashes:delete")),
                 s: Session = Depends(db.get_db)) -> dict:
    n = _drop_groups(s, [group_id])
    s.commit()
    if not n:
        raise ApiError(404, "crash_not_found", "Crash group not found.")
    audit.record("crash.group_deleted", actor=actor, resource_type="crash_group", resource_id=group_id, severity="warning")
    return {"deleted": n}


class BulkGroups(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=200)


@router.post("/admin/support/crashes/bulk-delete")
def bulk_groups(body: BulkGroups, actor: User = Depends(require_permission("crashes:delete")),
                s: Session = Depends(db.get_db)) -> dict:
    n = _drop_groups(s, list(set(body.ids)))
    s.commit()
    audit.record("crash.groups_bulk_deleted", actor=actor, resource_type="crash_group", severity="warning",
                 context={"count": n})
    return {"deleted": n}


@router.delete("/admin/support/crashes/{group_id}/events/{event_id}")
def delete_event(group_id: str, event_id: str, actor: User = Depends(require_permission("crashes:delete")),
                 s: Session = Depends(db.get_db)) -> dict:
    d = s.scalar(select(CrashDiagnostic).where(CrashDiagnostic.event_id == event_id, CrashDiagnostic.group_id == group_id))
    if d is None:
        raise ApiError(404, "crash_not_found", "Crash event not found.")
    s.execute(delete(CrashEvent).where(CrashEvent.id == event_id))
    g = s.get(Crash, group_id)
    if g and g.count > 0:
        g.count -= 1
    s.commit()
    audit.record("crash.event_deleted", actor=actor, resource_type="crash_event", resource_id=event_id, severity="notice")
    return {"deleted": 1}


@router.delete("/admin/support/crashes/{group_id}/diagnostics")
def clear_diagnostics(group_id: str, actor: User = Depends(require_permission("crashes:delete")),
                      s: Session = Depends(db.get_db)) -> dict:
    n = s.execute(delete(CrashDiagnostic).where(CrashDiagnostic.group_id == group_id)).rowcount or 0
    s.commit()
    audit.record("crash.diagnostics_cleared", actor=actor, resource_type="crash_group", resource_id=group_id,
                 severity="notice", context={"count": n})
    return {"deleted": n}
