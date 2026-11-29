import re
import json

from sqlalchemy import select

from database import db
import database.models
from database.support import Crash, Ticket, CrashDiagnostic
from sqlalchemy.orm import object_session
from services.github_reporter import (
    build_auto_labels,
    connect,
    ensure_labels_exist,
    invalidate_issue_caches,
    request,
    settings,
)


def publish_row(row, token, path):
    if row.github_number:
        return
    marker = f"<!-- nazar-report:{row.id} -->"
    page = 1
    while page <= 20:
        rows = request(
            "GET",
            path + "/issues",
            token,
            params={"state": "all", "per_page": 100, "page": page},
        )
        for issue in rows:
            if (
                "pull_request" not in issue
                and marker in (issue.get("body") or "").splitlines()
            ):
                row.github_number = issue["number"]
                return
        if len(rows) < 100:
            break
        page += 1
    if isinstance(row, Ticket):
        title = f"User report: {row.category} ({row.id[:8]})"
        labels = build_auto_labels(
            category=row.category,
            source="user-report",
        )
    else:
        title = f"Critical crash ({row.id[:12]})"
        labels = build_auto_labels(
            category="crash",
            app_version=getattr(row, "version", None),
            severity="critical",
            automated=True,
        )
    body = (f"### User report\n\n- Category: `{row.category}`\n- Report reference: `{row.id}`\n\nUser-submitted content is private. Review it in Support → User Reports before sharing.") if isinstance(row, Ticket) else ""
    if isinstance(row, Crash):
        # Only publish allowlisted technical metadata, never device or user data.
        exception = row.exception if re.fullmatch(r"[A-Za-z0-9_.$<>-]{1,120}", row.exception) else "Unhandled exception"
        version = row.version if re.fullmatch(r"[A-Za-z0-9.+-]{1,50}", row.version) else "Unknown"
        frame = row.frame if re.fullmatch(r"package:nazar_e_alam/[A-Za-z0-9_./-]+\.dart", row.frame) else "Private application frame"
        session = object_session(row)
        event = session.scalar(select(CrashDiagnostic).where(CrashDiagnostic.group_id == row.id).order_by(CrashDiagnostic.created_at.desc()).limit(1)) if session is not None else None
        payload = json.loads(event.payload) if event else {}
        diagnostics = payload.get("diagnostics") or {}
        platform = diagnostics.get("platform")
        channel = diagnostics.get("release_channel")
        labels = build_auto_labels(category="crash", app_version=version, severity="critical", automated=True, platform=platform, release_channel=channel)
        frames = []
        for f in payload.get("stack", [])[:40]:
            file, symbol = f.get("file", ""), f.get("symbol", "")
            if not re.fullmatch(r"package:nazar_e_alam/[A-Za-z0-9_./-]+\.dart", file) or not re.fullmatch(r"[A-Za-z0-9_.$<>:/-]{1,240}", symbol):
                continue
            pos = "".join(f":{f[k]}" for k in ("line", "column") if type(f.get(k)) is int and 1 <= f[k] <= 1000000)
            frames.append(f"#{len(frames)} {symbol} ({file}{pos})")
        title = f"{exception} in {version} ({row.id[:12]})"
        body = (f"### Critical application error\n\n"
                f"- Exception: `{exception}`\n- Release: `{version}`\n"
                f"- Application frame: `{frame}`\n- Occurrences at publication: {row.count}\n"
                f"- Crash group: `{row.id}`\n\n"
                "Open Support → Issues → Crashes in the private Nazar admin panel for recorded stack traces and device diagnostics.")
        if platform in ("android", "ios"):
            body += f"\n\nPlatform: `{platform}`"
        if channel in ("production", "development", "github", "playstore", "appstore"):
            body += f"\n\nRelease channel: `{channel}`"
        body += "\n\n### Application stack trace\n\n" + ("```text\n" + "\n".join(frames) + "\n```" if frames else "No shareable application frames recorded.")
    labels = ensure_labels_exist(labels, token, path)
    issue = request(
        "POST",
        path + "/issues",
        token,
        json={
            "title": title,
            "body": body + "\n\n" + marker,
            "labels": labels,
        },
    )
    row.github_number = issue["number"]
    invalidate_issue_caches()


def run():
    if not settings()["enabled"]:
        return
    token, path, _ = connect()
    for model in (Ticket, Crash):
        with db.session() as s:
            ids = list(
                s.scalars(
                    select(model.id).where(model.github_number.is_(None)).limit(50)
                )
            )
        for id in ids:
            with db.session() as s:
                row = s.scalar(select(model).where(model.id == id).with_for_update())
                if row:
                    publish_row(row, token, path)


if __name__ == "__main__":
    run()
