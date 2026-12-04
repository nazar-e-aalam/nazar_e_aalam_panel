from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from database import db
from database.models import DeviceProfile, Setting, User
from database.support import (
    Attachment,
    Crash,
    CrashDiagnostic,
    CrashEvent,
    Message,
    SupportNotification,
    Ticket,
    TicketDiagnostic,
    now,
)
from dependencies.auth import get_current_user, require_admin, require_permission
from schemas.support_diagnostics import Diagnostics, StackFrame
from services import github_reporter

try:
    from cache import cache as _app_cache
except ImportError:  # pragma: no cover
    _app_cache = None

log = logging.getLogger(__name__)
router = APIRouter(tags=["Support"])
read = Depends(require_permission("support:read"))
write = Depends(require_permission("support:write"))
manage = Depends(require_permission("support:integration"))
close_perm = Depends(require_permission("support:close"))
label_perm = Depends(require_permission("support:labels"))
moderate = Depends(require_permission("support:moderate"))

_ASSET_URL_RE = re.compile(
    r"https://github\.com/user-attachments/assets/[0-9a-fA-F-]{36}"
)
_MAX_IMAGE_BYTES = 6 * 1024 * 1024
_MAX_IMAGE_PIXELS = 16_000_000


def _user_perms(user: User) -> set[str]:
    codes: set[str] = set()
    for r in user.roles or []:
        codes.update(r.permissions_json or [])
    return codes


def _require_any_perm(user: User, *perms: str) -> None:
    if not user.is_admin:
        raise HTTPException(403, "Admin access required")
    codes = _user_perms(user)
    if "*" not in codes and not any(p in codes for p in perms):
        raise HTTPException(403, f"Missing permission: {' or '.join(perms)}")


def active_user(
    user: User = Depends(get_current_user), s: Session = Depends(db.get_db)
):
    if not user.is_admin and not s.scalar(
        select(DeviceProfile.id)
        .where(DeviceProfile.user_id == user.id, DeviceProfile.revoked.is_(False))
        .limit(1)
    ):
        raise HTTPException(403, "Active device required")
    return user


def _raise_reporter_http(exc: github_reporter.ReporterError) -> None:
    code = exc.status_code or 502
    if code == 404:
        raise HTTPException(404, str(exc)) from None
    if code in (400, 422):
        raise HTTPException(422, str(exc)) from None
    if code == 403:
        raise HTTPException(403, str(exc)) from None
    if code == 429:
        raise HTTPException(429, str(exc)) from None
    raise HTTPException(502, str(exc)) from None


def gh(method: str, suffix: str, **kwargs: Any) -> Any:
    try:
        return github_reporter.repo_request(method, suffix, **kwargs)
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


def issue(number: int) -> dict[str, Any]:
    row = gh("GET", f"/issues/{number}")
    if "pull_request" in row:
        raise HTTPException(404, "Not an issue")
    return row


class Create(BaseModel):
    request_id: UUID
    diagnostics: Diagnostics | None = None
    category: Literal["bug", "feature", "content", "other"]
    title: str = Field(min_length=3, max_length=160)
    description: str = Field(min_length=5, max_length=8000)


class Reply(BaseModel):
    body: str = Field(min_length=1, max_length=8000)


class Status(BaseModel):
    status: Literal["open", "in_review", "awaiting_user", "resolved", "closed"]


def data(t: Ticket) -> dict[str, Any]:
    return {
        k: getattr(t, k)
        for k in (
            "id",
            "category",
            "title",
            "description",
            "status",
            "created_at",
            "github_number",
        )
    }


def lookup(s: Session, id: str, user: User | None = None) -> Ticket:
    q = select(Ticket).where(Ticket.id == id)
    if user is not None:
        q = q.where(Ticket.user_id == user.id)
    t = s.scalar(q)
    if not t:
        raise HTTPException(404, "Ticket not found")
    return t


def attachment_list(s: Session, t: Ticket) -> list[dict[str, Any]]:
    return [
        {"id": a.id, "mime": a.mime, "size": a.size}
        for a in s.scalars(
            select(Attachment)
            .options(defer(Attachment.payload))
            .where(Attachment.ticket_id == t.id)
        )
    ]


def detail(s: Session, t: Ticket) -> dict[str, Any]:
    return {
        **data(t),
        "attachments": attachment_list(s, t),
        "messages": [
            {"id": m.id, "author": m.author, "body": m.body, "created_at": m.created_at}
            for m in s.scalars(
                select(Message)
                .where(Message.ticket_id == t.id)
                .order_by(Message.created_at, Message.id)
            )
        ],
    }


def listing(
    s: Session,
    user: User | None = None,
    skip: int = 0,
    limit: int = 50,
    status: str | None = None,
    q_text: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    q = select(Ticket)
    if user is not None:
        q = q.where(Ticket.user_id == user.id)
    if status:
        q = q.where(Ticket.status == status)
    if category:
        q = q.where(Ticket.category == category)
    if q_text and q_text.strip():
        like = f"%{q_text.strip()}%"
        q = q.where(
            or_(
                Ticket.title.ilike(like),
                Ticket.description.ilike(like),
                Ticket.id.ilike(like),
            )
        )
    total = s.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(
        s.scalars(
            q.order_by(Ticket.created_at.desc(), Ticket.id).offset(skip).limit(limit)
        )
    )
    items = []
    if rows and user is None:
        ticket_ids = [t.id for t in rows]
        msgs = list(
            s.scalars(
                select(Message)
                .where(Message.ticket_id.in_(ticket_ids))
                .order_by(Message.created_at, Message.id)
            )
        )
        by_ticket: dict[str, list[Message]] = {}
        for m in msgs:
            by_ticket.setdefault(m.ticket_id, []).append(m)
        for t in rows:
            t_msgs = by_ticket.get(t.id, [])
            last_author = t_msgs[-1].author if t_msgs else "user"
            awaiting_admin = t.status in ("open", "in_review") and (
                len(t_msgs) == 0 or last_author == "user"
            )
            items.append(
                {
                    **data(t),
                    "message_count": len(t_msgs),
                    "last_author": last_author,
                    "awaiting_response": awaiting_admin,
                }
            )
    else:
        items = [data(t) for t in rows]
    return {"items": items, "total": total}


def _push(t: Ticket, event: str) -> None:
    """Best-effort device push; never blocks or fails the request."""
    try:
        from services import fcm_service

        fcm_service.notify_support_event(t.user_id, t.id, event)
    except Exception:  # noqa: BLE001
        log.exception("support push failed")


@router.post("/support/tickets", status_code=201)
def create(
    body: Create, u: User = Depends(active_user), s: Session = Depends(db.get_db)
):
    s.scalar(select(User.id).where(User.id == u.id).with_for_update())
    old = s.scalar(
        select(Ticket).where(
            Ticket.user_id == u.id, Ticket.request_id == str(body.request_id)
        )
    )
    if old:
        return data(old)
    if (
        s.scalar(
            select(func.count())
            .select_from(Ticket)
            .where(
                Ticket.user_id == u.id, Ticket.created_at >= now() - timedelta(days=1)
            )
        )
        >= 2
        and not u.is_admin
    ):
        raise HTTPException(429, "Daily ticket limit reached")
    if len(body.title.strip()) < 3 or len(body.description.strip()) < 5:
        raise HTTPException(422, "Title or description is empty")
    t = Ticket(
        id=str(uuid4()),
        user_id=u.id,
        request_id=str(body.request_id),
        category=body.category,
        title=body.title.strip(),
        description=body.description.strip(),
    )
    s.add(t)
    s.flush()
    if body.diagnostics:
        s.add(
            TicketDiagnostic(
                ticket_id=t.id,
                payload=body.diagnostics.model_dump_json(exclude_none=True),
            )
        )
    s.commit()
    return data(t)


@router.get("/support/tickets")
def mine(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    u: User = Depends(active_user),
    s: Session = Depends(db.get_db),
):
    return listing(s, u, skip, limit)


@router.get("/support/tickets/{id}")
def get_mine(id: str, u: User = Depends(active_user), s: Session = Depends(db.get_db)):
    return detail(s, lookup(s, id, u))


def reply(s: Session, t: Ticket, body: Reply, author: str) -> dict[str, Any]:
    s.refresh(t, with_for_update=True)
    if t.status in ("closed", "resolved"):
        raise HTTPException(409, "Ticket is closed")
    if not body.body.strip():
        raise HTTPException(422, "Empty reply")
    if (
        s.scalar(
            select(func.count())
            .select_from(Message)
            .where(
                Message.ticket_id == t.id,
                Message.created_at >= now() - timedelta(hours=1),
            )
        )
        >= 30
    ):
        raise HTTPException(429, "Reply limit reached")
    s.add(
        Message(id=str(uuid4()), ticket_id=t.id, author=author, body=body.body.strip())
    )
    s.commit()
    return detail(s, t)


@router.post("/support/tickets/{id}/messages")
def user_reply(
    id: str,
    body: Reply,
    u: User = Depends(active_user),
    s: Session = Depends(db.get_db),
):
    return reply(s, lookup(s, id, u), body, "user")


@router.get("/admin/support/tickets")
def all_tickets(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    status: str | None = None,
    category: str | None = None,
    q: str | None = None,
    _=read,
    s: Session = Depends(db.get_db),
):
    return listing(s, None, skip, limit, status, q_text=q, category=category)


@router.get("/admin/support/stats")
def stats(_=read, s: Session = Depends(db.get_db)):
    status_counts = dict(
        s.execute(select(Ticket.status, func.count()).group_by(Ticket.status)).all()
    )
    cat_counts = dict(
        s.execute(select(Ticket.category, func.count()).group_by(Ticket.category)).all()
    )
    total_tickets = sum(int(v) for v in status_counts.values())

    open_tickets = list(
        s.scalars(
            select(Ticket)
            .where(Ticket.status.in_(("open", "in_review", "awaiting_user")))
            .order_by(Ticket.created_at.desc())
            .limit(200)
        )
    )
    awaiting_response = 0
    if open_tickets:
        t_ids = [t.id for t in open_tickets]
        msgs = list(
            s.scalars(
                select(Message)
                .where(Message.ticket_id.in_(t_ids))
                .order_by(Message.created_at, Message.id)
            )
        )
        last_by_ticket: dict[str, str] = {}
        for m in msgs:
            last_by_ticket[m.ticket_id] = m.author
        for t in open_tickets:
            last_author = last_by_ticket.get(t.id, "user")
            if t.status in ("open", "in_review") and last_author == "user":
                awaiting_response += 1

    cutoff = now() - timedelta(days=13)
    cutoff_day = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    day_keys = [
        (cutoff_day + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(14)
    ]
    ticket_days = {k: 0 for k in day_keys}
    for dt in s.scalars(
        select(Ticket.created_at).where(Ticket.created_at >= cutoff_day)
    ):
        if dt:
            k = dt.strftime("%Y-%m-%d")
            if k in ticket_days:
                ticket_days[k] += 1

    crash_days = {k: 0 for k in day_keys}
    for dt in s.scalars(
        select(CrashEvent.created_at).where(CrashEvent.created_at >= cutoff_day)
    ):
        if dt:
            k = dt.strftime("%Y-%m-%d")
            if k in crash_days:
                crash_days[k] += 1

    total_crashes = s.scalar(select(func.count()).select_from(Crash)) or 0
    unresolved_crashes = (
        s.scalar(
            select(func.count()).select_from(Crash).where(Crash.github_number.is_(None))
        )
        or 0
    )
    total_crash_events = s.scalar(select(func.coalesce(func.sum(Crash.count), 0))) or 0

    return {
        "open": int(status_counts.get("open", 0)),
        "in_review": int(status_counts.get("in_review", 0)),
        "awaiting_user": int(status_counts.get("awaiting_user", 0)),
        "resolved": int(status_counts.get("resolved", 0)),
        "closed": int(status_counts.get("closed", 0)),
        "total": total_tickets,
        "awaiting_response": awaiting_response,
        "by_category": {k: int(v) for k, v in cat_counts.items()},
        "crashes": {
            "groups": int(total_crashes),
            "unlinked_groups": int(unresolved_crashes),
            "total_occurrences": int(total_crash_events),
        },
        "trends": {
            "days": day_keys,
            "tickets": [ticket_days[k] for k in day_keys],
            "crashes": [crash_days[k] for k in day_keys],
        },
        "recent_tickets": [data(t) for t in open_tickets[:6]],
    }


@router.get("/admin/support/overview/github")
def overview_github(_=read):
    cache_key = "support:gh:overview"
    if _app_cache is not None:
        hit = _app_cache.get(cache_key)
        if isinstance(hit, dict):
            return hit

    try:
        counts = github_reporter.get_issue_counts()
        open_issues = gh(
            "GET",
            "/issues",
            params={
                "state": "open",
                "sort": "updated",
                "direction": "desc",
                "per_page": 100,
            },
        )
        open_list = [r for r in (open_issues or []) if "pull_request" not in r]
        pinned = github_reporter.get_pinned_issue_numbers()

        by_category = {
            "bug": 0,
            "enhancement": 0,
            "content-correction": 0,
            "crash-report": 0,
            "other": 0,
        }
        by_platform = {"android": 0, "ios": 0, "unspecified": 0}
        critical_count = 0

        for it in open_list:
            lbls = {
                (l.get("name") or "").lower()
                for l in (it.get("labels") or [])
                if isinstance(l, dict)
            }
            if "critical" in lbls or "regression" in lbls or "high-priority" in lbls:
                critical_count += 1
            matched_cat = False
            for key in (
                "bug",
                "enhancement",
                "content-correction",
                "crash-report",
                "other",
            ):
                if key in lbls:
                    by_category[key] += 1
                    matched_cat = True
                    break
            if not matched_cat:
                by_category["other"] += 1

            has_android = "android" in lbls
            has_ios = "ios" in lbls
            if has_android:
                by_platform["android"] += 1
            if has_ios:
                by_platform["ios"] += 1
            if not has_android and not has_ios:
                by_platform["unspecified"] += 1

        try:
            events_raw = gh("GET", "/issues/events", params={"per_page": 15}) or []
        except HTTPException:
            events_raw = []

        recent_activity = []
        for ev in events_raw:
            ev_issue = ev.get("issue") or {}
            if "pull_request" in ev_issue:
                continue
            recent_activity.append(
                {
                    "id": ev.get("id"),
                    "event": ev.get("event"),
                    "actor": (ev.get("actor") or {}).get("login"),
                    "created_at": ev.get("created_at"),
                    "issue_number": ev_issue.get("number"),
                    "issue_title": ev_issue.get("title"),
                    "label": (ev.get("label") or {}).get("name"),
                }
            )
            if len(recent_activity) >= 10:
                break

        recent_issues = []
        for it in open_list[:8]:
            recent_issues.append(
                {
                    "number": it.get("number"),
                    "title": it.get("title"),
                    "state": it.get("state"),
                    "comments": it.get("comments", 0),
                    "created_at": it.get("created_at"),
                    "updated_at": it.get("updated_at"),
                    "user": it.get("user"),
                    "labels": it.get("labels") or [],
                    "assignees": it.get("assignees") or [],
                    "pinned": it.get("number") in pinned,
                }
            )

        cfg = github_reporter.settings()
        payload = {
            "open_count": counts["open"],
            "closed_count": counts["closed"],
            "critical_count": critical_count,
            "sampled_open_count": len(open_list),
            "by_category": by_category,
            "by_platform": by_platform,
            "recent_issues": recent_issues,
            "recent_activity": recent_activity,
            "health": {
                "connected": True,
                "owner": cfg["owner"],
                "repo": cfg["repo"],
                "rate_limit": github_reporter.rate_limit_status(),
            },
        }
        if _app_cache is not None:
            _app_cache.set(cache_key, payload, ttl=20)
        return payload
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


@router.get("/admin/support/tickets/{id}")
def admin_detail(id: str, _=read, s: Session = Depends(db.get_db)):
    return detail(s, lookup(s, id))


@router.patch("/admin/support/tickets/{id}")
def change(id: str, body: Status, _=close_perm, s: Session = Depends(db.get_db)):
    t = lookup(s, id)
    if t.github_number and body.status in ("open", "closed", "resolved"):
        gh(
            "PATCH",
            f"/issues/{t.github_number}",
            json={"state": "open" if body.status == "open" else "closed"},
        )
        github_reporter.invalidate_issue_caches()
    t.status = body.status
    s.commit()
    _push(t, "status_changed")
    return data(t)


@router.post("/admin/support/tickets/{id}/messages")
def admin_reply(id: str, body: Reply, _=write, s: Session = Depends(db.get_db)):
    t = lookup(s, id)
    result = reply(s, t, body, "admin")
    _push(t, "admin_reply")
    s.add(
        SupportNotification(
            id=str(uuid4()),
            ticket_id=t.id,
            event=str(uuid4()),
            text="New private developer reply",
        )
    )
    s.commit()
    return result


@router.get("/admin/support/github")
def config(_=manage):
    return github_reporter.settings()


@router.post("/admin/support/github/test")
def test(_=manage):
    try:
        return github_reporter.test_connection()
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


class CrashBody(BaseModel):
    event_id: UUID
    severity: Literal["critical"]
    exception: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.]{0,119}$")
    frame: str = Field(pattern=r"^[A-Za-z0-9_./:$-]{1,240}$")
    version: str = Field(pattern=r"^[A-Za-z0-9.+-]{1,50}$")
    consent: Literal[True]
    diagnostics: Diagnostics | None = None
    stack: list[StackFrame] = Field(default_factory=list, max_length=40)
    fatal: Literal[True] = True


@router.post("/support/crash-report")
@router.post("/crashes/report")
def crash(
    body: CrashBody, u: User = Depends(active_user), s: Session = Depends(db.get_db)
):

    if not body.frame.startswith("package:nazar_e_alam/") or ".." in body.frame:
        raise HTTPException(422, "Application package frame required")
    s.scalar(select(User.id).where(User.id == u.id).with_for_update())
    previous = s.get(CrashEvent, str(body.event_id))
    if previous:
        if previous.user_id != u.id:
            raise HTTPException(409, "Event ID already used")
        return {"accepted": True, "duplicate": True}
    if (
        s.scalar(
            select(func.count())
            .select_from(CrashEvent)
            .where(
                CrashEvent.user_id == u.id,
                CrashEvent.created_at >= now() - timedelta(days=1),
            )
        )
        >= 20
    ):
        raise HTTPException(429, "Daily crash limit reached")
    fingerprint = sha256((body.exception + "\n" + body.frame).encode()).hexdigest()
    try:
        with s.begin_nested():
            s.add(
                Crash(
                    id=fingerprint,
                    exception=body.exception,
                    frame=body.frame,
                    version=body.version,
                    count=0,
                )
            )
            s.flush()
    except IntegrityError:
        pass
    group = s.scalar(select(Crash).where(Crash.id == fingerprint).with_for_update())
    group.count += 1
    s.add(CrashEvent(id=str(body.event_id), user_id=u.id))
    try:
        s.flush()
        s.add(
            CrashDiagnostic(
                event_id=str(body.event_id),
                group_id=fingerprint,
                payload=json.dumps(
                    {
                        "version": body.version,
                        "diagnostics": body.diagnostics.model_dump(exclude_none=True)
                        if body.diagnostics
                        else {},
                        "stack": [f.model_dump(exclude_none=True) for f in body.stack],
                    },
                    ensure_ascii=True,
                ),
            )
        )
        s.commit()
    except IntegrityError:
        s.rollback()
        previous = s.get(CrashEvent, str(body.event_id))
        if previous and previous.user_id == u.id:
            return {"accepted": True, "duplicate": True}
        if previous:
            raise HTTPException(409, "Event ID already used")
        raise
    return {"accepted": True, "fingerprint": fingerprint}


@router.get("/admin/support/crashes")
def crashes(_=read, s: Session = Depends(db.get_db)):
    return [
        {
            k: getattr(c, k)
            for k in (
                "id",
                "exception",
                "frame",
                "version",
                "count",
                "created_at",
                "github_number",
            )
        }
        for c in s.scalars(select(Crash).order_by(Crash.count.desc()).limit(100))
    ]


@router.post("/admin/support/tickets", status_code=201)
def admin_create(body: Create, u: User = write, s: Session = Depends(db.get_db)):
    return create(body, u, s)


def _process_uploaded_image(file: UploadFile) -> bytes:
    raw = file.file.read(_MAX_IMAGE_BYTES + 1)
    if len(raw) > _MAX_IMAGE_BYTES:
        raise HTTPException(413, "Maximum 6 MiB per image")
    try:
        with Image.open(BytesIO(raw)) as im:
            if (
                im.format not in ("JPEG", "PNG", "WEBP")
                or im.width * im.height > _MAX_IMAGE_PIXELS
                or getattr(im, "is_animated", False)
            ):
                raise ValueError("Unsupported image")
            im = ImageOps.exif_transpose(im).convert("RGB")
            out = BytesIO()
            im.save(out, "JPEG", quality=90, optimize=True)
            payload = out.getvalue()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Invalid or unsupported image") from None
    if len(payload) > _MAX_IMAGE_BYTES:
        raise HTTPException(413, "Processed image exceeds limit")
    return payload


def upload(s: Session, t: Ticket, file: UploadFile) -> dict[str, Any]:
    if t.status in ("closed", "resolved"):
        raise HTTPException(409, "Ticket is closed")
    payload = _process_uploaded_image(file)
    s.refresh(t, with_for_update=True)
    if t.status in ("closed", "resolved"):
        raise HTTPException(409, "Ticket is closed")
    if (
        s.scalar(
            select(func.count())
            .select_from(Attachment)
            .where(Attachment.ticket_id == t.id)
        )
        >= 10
    ):
        raise HTTPException(409, "Maximum 10 images per ticket")
    a = Attachment(
        id=str(uuid4()),
        ticket_id=t.id,
        mime="image/jpeg",
        size=len(payload),
        payload=payload,
    )
    s.add(a)
    s.commit()
    return {"id": a.id, "mime": a.mime, "size": a.size}


def download(s: Session, t: Ticket, aid: str) -> Response:
    a = s.scalar(
        select(Attachment).where(Attachment.ticket_id == t.id, Attachment.id == aid)
    )
    if not a:
        raise HTTPException(404, "Attachment not found")
    return Response(
        a.payload,
        media_type=a.mime,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/support/tickets/{id}/attachments", status_code=201)
def user_upload(
    id: str,
    file: UploadFile = File(...),
    u: User = Depends(active_user),
    s: Session = Depends(db.get_db),
):
    return upload(s, lookup(s, id, u), file)


@router.get("/support/tickets/{id}/attachments/{aid}")
def user_image(
    id: str, aid: str, u: User = Depends(active_user), s: Session = Depends(db.get_db)
):
    return download(s, lookup(s, id, u), aid)


@router.post("/admin/support/tickets/{id}/attachments", status_code=201)
def admin_upload(
    id: str, file: UploadFile = File(...), _=write, s: Session = Depends(db.get_db)
):
    return upload(s, lookup(s, id), file)


@router.get("/admin/support/tickets/{id}/attachments/{aid}")
def admin_image(id: str, aid: str, _=read, s: Session = Depends(db.get_db)):
    return download(s, lookup(s, id), aid)


@router.post("/admin/support/github/labels")
def labels(_=label_perm):
    try:
        return github_reporter.init_labels()
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


@router.post("/admin/support/tickets/{id}/publish")
def publish(id: str, _=manage, s: Session = Depends(db.get_db)):
    from tools.sync_support import publish_row

    t = s.scalar(select(Ticket).where(Ticket.id == id).with_for_update())
    if not t:
        raise HTTPException(404, "Ticket not found")
    try:
        token, path, _ = github_reporter.connect()
        publish_row(t, token, path)
        s.commit()
        return data(t)
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


TEMPLATES = {
    "bug": [
        "Description",
        "Steps to reproduce",
        "Expected behavior",
        "Actual behavior",
    ],
    "feature": ["Proposed feature", "Use case", "Expected benefit"],
    "content": ["Module", "Existing content", "Suggested correction", "Source"],
    "other": ["Description"],
    "crash": ["Exception", "Application frame", "Version"],
}


@router.get("/support/templates")
def templates(u: User = Depends(active_user)):
    return {k: v for k, v in TEMPLATES.items() if k != "crash"}


@router.get("/support/limits")
def limits(u: User = Depends(active_user), s: Session = Depends(db.get_db)):
    used = (
        s.scalar(
            select(func.count())
            .select_from(Ticket)
            .where(
                Ticket.user_id == u.id, Ticket.created_at >= now() - timedelta(days=1)
            )
        )
        or 0
    )
    return {"limit": 2, "remaining": max(0, 2 - used), "window_hours": 24}


class IssueCreate(BaseModel):
    category: Literal["bug", "feature", "content", "other", "crash"]
    title: str = Field(min_length=3, max_length=160)
    fields: dict[str, str] = Field(default_factory=dict)
    description: str | None = Field(default=None, min_length=1, max_length=60000)
    labels: list[str] = Field(default_factory=list, max_length=25)
    assignees: list[str] = Field(default_factory=list, max_length=10)
    milestone: int | None = Field(default=None, ge=1)
    platform: Literal["android", "ios"] | None = None
    release_channel: Literal["production", "development"] | None = None
    app_version: str | None = Field(default=None, max_length=40)
    severity: Literal["critical", "high-priority"] | None = None
    automated: bool = False
    source: Literal["user-report"] | None = None
    images: list[str] = Field(default_factory=list, max_length=10)
    consent: Literal[True]


class IssueEdit(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=160)
    body: str | None = Field(default=None, max_length=60000)
    labels: list[str] | None = Field(default=None, max_length=30)
    assignees: list[str] | None = Field(default=None, max_length=10)
    milestone: int | None = Field(default=None, ge=1)


class LabelBody(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    color: str = Field(pattern=r"^[0-9a-fA-F]{6}$")
    description: str = Field(default="", max_length=100)


class IssueStateChange(BaseModel):
    reason: Literal["completed", "not_planned"] = "completed"
    lock_reason: Literal["off-topic", "too heated", "resolved", "spam"] | None = None
    comment: str | None = Field(default=None, max_length=8000)


class IssueBulkAction(BaseModel):
    numbers: list[int] = Field(min_length=1, max_length=50)
    action: Literal["close", "not_planned", "reopen", "add_labels", "remove_labels"]
    labels: list[str] = Field(default_factory=list, max_length=20)


@router.get("/admin/support/issues")
def issues(
    state: Literal["open", "closed", "all"] = "open",
    page: int = Query(1, ge=1),
    per_page: int = Query(30, ge=1, le=100),
    q: str | None = Query(default=None, max_length=200),
    labels: str | None = None,
    assignee: str | None = None,
    author: str | None = None,
    milestone: str | None = None,
    platform: Literal["android", "ios"] | None = None,
    channel: Literal["production", "development"] | None = None,
    issue_type: Literal[
        "bug", "enhancement", "content-correction", "crash-report", "other"
    ]
    | None = None,
    sort: Literal["created", "updated", "comments"] = "created",
    direction: Literal["desc", "asc"] = "desc",
    _=read,
):
    label_list: list[str] = []
    if labels:
        label_list.extend(x.strip() for x in labels.split(",") if x.strip())
    if platform and platform not in label_list:
        label_list.append(platform)
    if channel and channel not in label_list:
        label_list.append(channel)
    if issue_type and issue_type not in label_list:
        label_list.append(issue_type)
    try:
        return github_reporter.list_issues(
            state=state,
            page=page,
            per_page=per_page,
            q=q,
            labels=label_list,
            assignee=assignee,
            author=author,
            milestone=milestone,
            sort=sort,
            direction=direction,
        )
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


@router.post("/admin/support/issues")
def new_issue(body: IssueCreate, _=write):
    if body.description is None:
        expected = set(TEMPLATES[body.category])
        if set(body.fields) != expected or any(
            len(v) > 8000 for v in body.fields.values()
        ):
            raise HTTPException(422, "Invalid template fields")
    if any(not _ASSET_URL_RE.fullmatch(v) for v in body.images):
        raise HTTPException(422, "Invalid attachment URL")

    text = (
        body.description.strip()
        if body.description is not None
        else "\n\n".join(f"### {k}\n{body.fields[k]}" for k in TEMPLATES[body.category])
    )

    meta_lines: list[str] = []
    if body.platform:
        meta_lines.append(f"- **Platform:** {body.platform}")
    if body.release_channel:
        meta_lines.append(f"- **Release channel:** {body.release_channel}")
    if body.app_version:
        meta_lines.append(f"- **App version:** {body.app_version.strip()}")
    if body.severity:
        meta_lines.append(f"- **Severity:** {body.severity}")
    if meta_lines and not any(
        h in text.lower() for h in ("**platform:**", "### environment")
    ):
        text += "\n\n### Environment\n" + "\n".join(meta_lines)

    if body.images:
        text += "\n\n### Images\n\n" + "\n".join(
            f'<img src="{v}" width="180" alt="Screenshot">' for v in body.images
        )

    final_labels = github_reporter.build_auto_labels(
        category=body.category,
        platform=body.platform,
        release_channel=body.release_channel,
        app_version=body.app_version,
        severity=body.severity,
        source=body.source,
        automated=body.automated,
        explicit=body.labels,
    )
    final_labels = github_reporter.ensure_labels_exist(final_labels)

    payload: dict[str, Any] = {
        "title": body.title.strip(),
        "body": text,
        "labels": final_labels,
    }
    if body.assignees:
        payload["assignees"] = body.assignees
    if body.milestone is not None:
        payload["milestone"] = body.milestone

    created = gh("POST", "/issues", json=payload)
    github_reporter.invalidate_issue_caches()
    return created


@router.post("/admin/support/issues/bulk")
def bulk_issues(
    body: IssueBulkAction,
    user: User = Depends(require_admin),
):
    if body.action in ("close", "not_planned", "reopen"):
        _require_any_perm(user, "support:close")
    else:
        _require_any_perm(user, "support:write", "support:labels")

    target_labels = [x.strip() for x in body.labels if x and x.strip()]
    if body.action in ("add_labels", "remove_labels") and not target_labels:
        raise HTTPException(422, "Select at least one label")

    succeeded: list[int] = []
    failed: list[dict[str, Any]] = []

    for num in dict.fromkeys(body.numbers):
        try:
            row = issue(num)
            if body.action == "close":
                gh(
                    "PATCH",
                    f"/issues/{num}",
                    json={"state": "closed", "state_reason": "completed"},
                )
            elif body.action == "not_planned":
                gh(
                    "PATCH",
                    f"/issues/{num}",
                    json={"state": "closed", "state_reason": "not_planned"},
                )
            elif body.action == "reopen":
                gh(
                    "PATCH",
                    f"/issues/{num}",
                    json={"state": "open", "state_reason": "reopened"},
                )
            elif body.action == "add_labels":
                current = [
                    l["name"] for l in (row.get("labels") or []) if l.get("name")
                ]
                merged = list(dict.fromkeys([*current, *target_labels]))[:30]
                gh("PATCH", f"/issues/{num}", json={"labels": merged})
            elif body.action == "remove_labels":
                remove_set = {x.lower() for x in target_labels}
                current = [
                    l["name"]
                    for l in (row.get("labels") or [])
                    if l.get("name") and l["name"].lower() not in remove_set
                ]
                gh("PATCH", f"/issues/{num}", json={"labels": current})
            succeeded.append(num)
        except HTTPException as exc:
            failed.append({"number": num, "error": str(exc.detail)})

    github_reporter.invalidate_issue_caches()
    return {"succeeded": succeeded, "failed": failed}


@router.get("/admin/support/issues/{number}")
def issue_detail(number: int, _=read):
    row = issue(number)
    pinned = github_reporter.get_pinned_issue_numbers()
    row["pinned"] = number in pinned
    return row


@router.patch("/admin/support/issues/{number}")
def issue_edit(number: int, body: IssueEdit, _=write):
    issue(number)
    payload = body.model_dump(exclude_unset=True)
    if "title" in payload and payload["title"] is not None:
        payload["title"] = payload["title"].strip()
    if "labels" in payload and payload["labels"] is not None:
        payload["labels"] = github_reporter.ensure_labels_exist(payload["labels"])
    updated = gh("PATCH", f"/issues/{number}", json=payload)
    github_reporter.invalidate_issue_caches()
    return updated


@router.get("/admin/support/issues/{number}/comments")
def comments(number: int, page: int = Query(1, ge=1), _=read):
    issue(number)
    return gh(
        "GET", f"/issues/{number}/comments", params={"page": page, "per_page": 100}
    )


@router.post("/admin/support/issues/{number}/comments")
def comment(number: int, body: Reply, _=write):
    issue(number)
    created = gh("POST", f"/issues/{number}/comments", json={"body": body.body})
    github_reporter.invalidate_issue_caches()
    return created


@router.get("/admin/support/issues/{number}/timeline")
def issue_timeline(number: int, _=read):
    issue(number)
    try:
        items = gh(
            "GET",
            f"/issues/{number}/timeline",
            params={"per_page": 100},
        )
        return items or []
    except HTTPException:
        comments_list = (
            gh("GET", f"/issues/{number}/comments", params={"per_page": 100}) or []
        )
        events_list = (
            gh("GET", f"/issues/{number}/events", params={"per_page": 100}) or []
        )
        merged = [{**c, "event": "commented"} for c in comments_list] + list(
            events_list
        )
        merged.sort(key=lambda x: x.get("created_at") or "")
        return merged


@router.post("/admin/support/issues/{number}/{action}")
def state_change(
    number: int,
    action: Literal["close", "reopen", "lock", "unlock", "pin", "unpin"],
    body: IssueStateChange = IssueStateChange(),
    _=close_perm,
):
    issue(number)
    if action in ("pin", "unpin"):
        try:
            return github_reporter.set_issue_pinned(number, pin=(action == "pin"))
        except github_reporter.ReporterError as e:
            _raise_reporter_http(e)
    if action in ("lock", "unlock"):
        if action == "lock":
            kwargs = (
                {"json": {"lock_reason": body.lock_reason}} if body.lock_reason else {}
            )
            gh("PUT", f"/issues/{number}/lock", **kwargs)
        else:
            gh("DELETE", f"/issues/{number}/lock")
        github_reporter.invalidate_issue_caches()
        return {"ok": True}
    if body.comment and body.comment.strip():
        gh("POST", f"/issues/{number}/comments", json={"body": body.comment.strip()})
    payload = {
        "state": "closed" if action == "close" else "open",
        "state_reason": body.reason if action == "close" else "reopened",
    }
    updated = gh("PATCH", f"/issues/{number}", json=payload)
    github_reporter.invalidate_issue_caches()
    return updated


@router.get("/admin/support/labels")
def repo_labels(page: int = Query(1, ge=1), _=read):
    return gh("GET", "/labels", params={"page": page, "per_page": 100})


@router.post("/admin/support/labels")
def create_label(body: LabelBody, _=label_perm):
    res = gh("POST", "/labels", json=body.model_dump())
    github_reporter.invalidate_issue_caches()
    return res


@router.patch("/admin/support/labels/{name}")
def edit_label(name: str, body: LabelBody, _=label_perm):
    res = gh(
        "PATCH",
        "/labels/" + quote(name, safe=""),
        json={
            "new_name": body.name,
            "color": body.color,
            "description": body.description,
        },
    )
    github_reporter.invalidate_issue_caches()
    return res


@router.delete("/admin/support/labels/{name}")
def delete_label(name: str, _=label_perm):
    res = gh("DELETE", "/labels/" + quote(name, safe=""))
    github_reporter.invalidate_issue_caches()
    return res


@router.get("/admin/support/assignees")
def assignees(page: int = Query(1, ge=1), _=read):
    return gh("GET", "/assignees", params={"page": page, "per_page": 100})


@router.get("/admin/support/milestones")
def milestones(
    state: Literal["open", "closed", "all"] = "open",
    page: int = Query(1, ge=1),
    _=read,
):
    return gh(
        "GET",
        "/milestones",
        params={"state": state, "page": page, "per_page": 100},
    )


@router.post("/admin/support/attachments")
def github_image(file: UploadFile = File(...), _=write):
    payload = _process_uploaded_image(file)
    try:
        return {"url": github_reporter.upload_image(payload)}
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


@router.post("/webhooks/github/reporter")
async def webhook(req: Request, s: Session = Depends(db.get_db)):
    secret = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    raw = await req.body()
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(413, "Too large")
    if not secret or not hmac.compare_digest(
        "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(),
        req.headers.get("X-Hub-Signature-256", ""),
    ):
        raise HTTPException(403, "Invalid signature")
    try:
        p = json.loads(raw)
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Invalid JSON") from None
    if not isinstance(p, dict):
        raise HTTPException(400, "Invalid payload")
    event = req.headers.get("X-GitHub-Event")
    delivery = req.headers.get("X-GitHub-Delivery", "")
    cfg = github_reporter.settings()
    if (
        p.get("repository", {}).get("full_name", "").lower()
        != f"{cfg['owner']}/{cfg['repo']}".lower()
    ):
        return {"ignored": True}

    github_reporter.invalidate_issue_caches()

    issue_data = p.get("issue", {})
    action = p.get("action")
    if not delivery or len(delivery) > 100 or not issue_data.get("number"):
        return {"ignored": True}
    t = s.scalar(
        select(Ticket)
        .where(Ticket.github_number == issue_data["number"])
        .with_for_update()
    )
    if not t or s.scalar(
        select(SupportNotification.id).where(SupportNotification.event == delivery)
    ):
        return {"ignored": True}
    if event == "issues" and action in ("closed", "reopened"):
        t.status = issue_data["state"]
        message = "Your report was " + action
    elif event == "issue_comment" and action == "created":
        c = p["comment"]
        message = "New reply to your report"
        s.add(
            Message(
                id=str(uuid4()),
                ticket_id=t.id,
                author="admin",
                body=c.get("body", "")[:8000],
            )
        )
    else:
        return {"ignored": True}
    s.add(
        SupportNotification(
            id=str(uuid4()), ticket_id=t.id, event=delivery, text=message
        )
    )
    s.commit()
    return {"ok": True}


@router.get("/support/notifications")
def notifications(u: User = Depends(active_user), s: Session = Depends(db.get_db)):
    return [
        {k: getattr(n, k) for k in ("id", "ticket_id", "text", "read", "created_at")}
        for n in s.scalars(
            select(SupportNotification)
            .join(Ticket)
            .where(Ticket.user_id == u.id)
            .order_by(SupportNotification.created_at.desc())
            .limit(100)
        )
    ]


@router.post("/support/notifications/{id}/read")
def mark_read(id: str, u: User = Depends(active_user), s: Session = Depends(db.get_db)):
    n = s.scalar(
        select(SupportNotification)
        .join(Ticket)
        .where(Ticket.user_id == u.id, SupportNotification.id == id)
    )
    if not n:
        raise HTTPException(404, "Not found")
    n.read = True
    s.commit()
    return {"ok": True}


@router.get("/support/notifications/unread-count")
def unread_count(u: User = Depends(active_user), s: Session = Depends(db.get_db)):
    return {
        "count": s.scalar(
            select(func.count())
            .select_from(SupportNotification)
            .join(Ticket)
            .where(Ticket.user_id == u.id, SupportNotification.read.is_(False))
        )
    }


@router.post("/support/notifications/read-all")
def read_all(u: User = Depends(active_user), s: Session = Depends(db.get_db)):
    for n in s.scalars(
        select(SupportNotification)
        .join(Ticket)
        .where(Ticket.user_id == u.id, SupportNotification.read.is_(False))
    ):
        n.read = True
    s.commit()
    return {"ok": True}


@router.patch("/admin/support/issues/{number}/comments/{comment_id}")
def edit_comment(number: int, comment_id: int, body: Reply, _=moderate):
    issue(number)
    c = gh("GET", f"/issues/comments/{comment_id}")
    if not c.get("issue_url", "").endswith(f"/issues/{number}"):
        raise HTTPException(404, "Comment not found")
    res = gh("PATCH", f"/issues/comments/{comment_id}", json={"body": body.body})
    github_reporter.invalidate_issue_caches()
    return res


@router.delete("/admin/support/issues/{number}/comments/{comment_id}")
def remove_comment(number: int, comment_id: int, _=moderate):
    issue(number)
    c = gh("GET", f"/issues/comments/{comment_id}")
    if not c.get("issue_url", "").endswith(f"/issues/{number}"):
        raise HTTPException(404, "Comment not found")
    gh("DELETE", f"/issues/comments/{comment_id}")
    github_reporter.invalidate_issue_caches()
    return {"ok": True}


def _load_admin_notif_state(s: Session, user_id: int) -> dict[str, Any]:
    row = s.scalar(
        select(Setting).where(
            Setting.context == f"user:{user_id}",
            Setting.name == "support_notif_state",
        )
    )
    if not row or not row.value:
        return {"read_ids": [], "read_all_before": None}
    try:
        parsed = json.loads(row.value)
        if isinstance(parsed, dict):
            return {
                "read_ids": list(parsed.get("read_ids") or [])[-300:],
                "read_all_before": parsed.get("read_all_before"),
            }
    except (ValueError, TypeError):
        pass
    return {"read_ids": [], "read_all_before": None}


def _save_admin_notif_state(
    s: Session, user_id: int, state_obj: dict[str, Any]
) -> None:
    ctx = f"user:{user_id}"
    row = s.scalar(
        select(Setting).where(
            Setting.context == ctx,
            Setting.name == "support_notif_state",
        )
    )
    payload = json.dumps(
        {
            "read_ids": list(dict.fromkeys(state_obj.get("read_ids") or []))[-300:],
            "read_all_before": state_obj.get("read_all_before"),
        }
    )
    if row is None:
        s.add(Setting(name="support_notif_state", value=payload, context=ctx))
    else:
        row.value = payload
    s.commit()


def _is_admin_notif_read(
    nid: str, created_at: datetime | None, state_obj: dict[str, Any]
) -> bool:
    if nid in (state_obj.get("read_ids") or []):
        return True
    cutoff = state_obj.get("read_all_before")
    if cutoff and created_at:
        try:
            cutoff_dt = datetime.fromisoformat(
                str(cutoff).replace("Z", "+00:00")
            ).replace(tzinfo=None)
            if created_at <= cutoff_dt:
                return True
        except ValueError:
            pass
    return False


def _collect_admin_notifications(s: Session, user_id: int) -> list[dict[str, Any]]:
    state_obj = _load_admin_notif_state(s, user_id)
    items: list[dict[str, Any]] = []

    rows = s.execute(
        select(SupportNotification, Ticket)
        .join(Ticket, SupportNotification.ticket_id == Ticket.id)
        .order_by(SupportNotification.created_at.desc())
        .limit(60)
    ).all()
    for n, t in rows:
        nid = f"notif:{n.id}"
        items.append(
            {
                "id": nid,
                "kind": "webhook" if n.event else "activity",
                "ticket_id": n.ticket_id,
                "github_number": t.github_number,
                "title": t.title,
                "category": t.category,
                "text": n.text,
                "created_at": n.created_at,
                "read": _is_admin_notif_read(nid, n.created_at, state_obj),
            }
        )

    recent_tickets = list(
        s.scalars(select(Ticket).order_by(Ticket.created_at.desc()).limit(40))
    )
    for t in recent_tickets:
        nid = f"ticket:{t.id}"
        items.append(
            {
                "id": nid,
                "kind": "new_report",
                "ticket_id": t.id,
                "github_number": t.github_number,
                "title": t.title,
                "category": t.category,
                "text": f"New {t.category} user report: {t.title}",
                "created_at": t.created_at,
                "read": _is_admin_notif_read(nid, t.created_at, state_obj),
            }
        )

    user_msgs = s.execute(
        select(Message, Ticket)
        .join(Ticket, Message.ticket_id == Ticket.id)
        .where(Message.author == "user")
        .order_by(Message.created_at.desc())
        .limit(40)
    ).all()
    for m, t in user_msgs:
        nid = f"msg:{m.id}"
        snippet = m.body[:90] + ("…" if len(m.body) > 90 else "")
        items.append(
            {
                "id": nid,
                "kind": "user_reply",
                "ticket_id": t.id,
                "github_number": t.github_number,
                "title": t.title,
                "category": t.category,
                "text": f"User replied on '{t.title}': {snippet}",
                "created_at": m.created_at,
                "read": _is_admin_notif_read(nid, m.created_at, state_obj),
            }
        )

    crash_rows = list(
        s.scalars(select(Crash).order_by(Crash.created_at.desc()).limit(20))
    )
    for c in crash_rows:
        nid = f"crash:{c.id}"
        items.append(
            {
                "id": nid,
                "kind": "crash",
                "crash_id": c.id,
                "github_number": c.github_number,
                "title": c.exception,
                "category": "crash",
                "text": f"Crash group {c.exception} ({c.count} occurrences on v{c.version})",
                "created_at": c.created_at,
                "read": _is_admin_notif_read(nid, c.created_at, state_obj),
            }
        )

    items.sort(key=lambda x: x.get("created_at") or datetime.min, reverse=True)
    return items[:100]


@router.get("/admin/support/notifications")
def admin_notifications(user: User = read, s: Session = Depends(db.get_db)):
    return _collect_admin_notifications(s, user.id)


@router.get("/admin/support/notifications/unread-count")
def admin_notifications_unread_count(
    user: User = read, s: Session = Depends(db.get_db)
):
    items = _collect_admin_notifications(s, user.id)
    return {"count": sum(1 for item in items if not item["read"])}


@router.post("/admin/support/notifications/{id}/read")
def admin_mark_notification_read(
    id: str, user: User = read, s: Session = Depends(db.get_db)
):
    state_obj = _load_admin_notif_state(s, user.id)
    read_ids = list(state_obj.get("read_ids") or [])
    if id not in read_ids:
        read_ids.append(id)
    state_obj["read_ids"] = read_ids
    _save_admin_notif_state(s, user.id, state_obj)
    return {"ok": True}


@router.post("/admin/support/notifications/read-all")
def admin_read_all_notifications(user: User = read, s: Session = Depends(db.get_db)):
    state_obj = _load_admin_notif_state(s, user.id)
    state_obj["read_all_before"] = datetime.now(UTC).replace(tzinfo=None).isoformat()
    _save_admin_notif_state(s, user.id, state_obj)
    return {"ok": True}


@router.post("/admin/support/github/diagnostics")
def diagnostics(_=manage):
    return github_reporter.diagnostics()


@router.post("/admin/support/github/test-upload")
def test_upload(_=manage):
    out = BytesIO()
    Image.new("RGB", (64, 64), "#e87530").save(out, "JPEG")
    try:
        return {"url": github_reporter.upload_image(out.getvalue())}
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


@router.post("/admin/support/crashes/{id}/publish")
def publish_crash(id: str, _=write, s: Session = Depends(db.get_db)):
    from tools.sync_support import publish_row

    row = s.scalar(select(Crash).where(Crash.id == id).with_for_update())
    if not row:
        raise HTTPException(404, "Crash group not found")
    try:
        token, path, _ = github_reporter.connect()
        publish_row(row, token, path)
        s.commit()
        return {"github_number": row.github_number}
    except github_reporter.ReporterError as e:
        _raise_reporter_http(e)


@router.get("/support/config")
def mobile_support_config(u: User = Depends(active_user)):
    return {
        "manual_reports": True,
        "crash_reports": True,
        "critical_only": True,
        "consent_required": True,
        "email_required": False,
        "manual_daily_limit": 2,
        "crash_daily_limit": 20,
        "window_hours": 24,
        "max_images": 10,
        "max_image_bytes": _MAX_IMAGE_BYTES,
        "max_image_pixels": _MAX_IMAGE_PIXELS,
        "max_stack_frames": 40,
        "categories": ["bug", "feature", "content", "other"],
    }


@router.get("/admin/support/crashes/{id}/diagnostics")
def crash_diagnostics(
    id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    _=read,
    s: Session = Depends(db.get_db),
):
    group = s.get(Crash, id)
    if not group:
        raise HTTPException(404, "Crash group not found")
    q = select(CrashDiagnostic).where(CrashDiagnostic.group_id == id)
    total = s.scalar(select(func.count()).select_from(q.subquery())) or 0
    affected = (
        s.scalar(
            select(func.count(func.distinct(CrashEvent.user_id)))
            .join(CrashDiagnostic, CrashDiagnostic.event_id == CrashEvent.id)
            .where(CrashDiagnostic.group_id == id)
        )
        or 0
    )
    rows = s.scalars(
        q.order_by(CrashDiagnostic.created_at.desc(), CrashDiagnostic.event_id)
        .offset(skip)
        .limit(limit)
    )
    return {
        "fingerprint": id,
        "group": {k: getattr(group, k) for k in ("id", "exception", "frame", "version", "count", "created_at", "github_number")},
        "occurrences": group.count,
        "recorded_events": total,
        "affected_users_recorded": affected,
        "items": [
            {
                "event_id": r.event_id,
                "created_at": r.created_at,
                **json.loads(r.payload),
            }
            for r in rows
        ],
    }


@router.get("/admin/support/tickets/{id}/diagnostics")
def ticket_diagnostics(id: str, _=read, s: Session = Depends(db.get_db)):
    lookup(s, id)
    row = s.get(TicketDiagnostic, id)
    return {"diagnostics": json.loads(row.payload) if row else None}
