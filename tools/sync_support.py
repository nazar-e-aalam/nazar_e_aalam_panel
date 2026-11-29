from sqlalchemy import select

from database import db
from database.support import Crash, Ticket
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
    labels = ensure_labels_exist(labels, token, path)
    issue = request(
        "POST",
        path + "/issues",
        token,
        json={
            "title": title,
            "body": "Review the report in the private Nazar admin panel.\n\n" + marker,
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
