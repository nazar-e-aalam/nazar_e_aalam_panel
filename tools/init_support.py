from sqlalchemy import select

from database import db
from database.models import Role
from database.support import (
    Attachment,
    Crash,
    CrashDiagnostic,
    CrashEvent,
    Message,
    SupportNotification,
    Ticket,
    TicketDiagnostic,
)


def run():
    for model in (
        Ticket,
        Message,
        Crash,
        CrashEvent,
        Attachment,
        SupportNotification,
        CrashDiagnostic,
        TicketDiagnostic,
    ):
        model.__table__.create(db.engine, checkfirst=True)
    with db.session() as s:
        role = s.scalar(select(Role).where(Role.alias == "super-admin"))
        if role:
            role.permissions_json = sorted(
                set(role.permissions_json or [])
                | {
                    "support:read",
                    "support:write",
                    "support:integration",
                    "support:close",
                    "support:labels",
                    "support:moderate",
                }
            )


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--labels", action="store_true")
    args = p.parse_args()
    run()
    if args.labels:
        from services.github_reporter import init_labels

        print(init_labels())
    print("Support tables and permissions initialized")
