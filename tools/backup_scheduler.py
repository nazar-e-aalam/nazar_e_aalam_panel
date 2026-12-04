"""Backup scheduler CLI — run by a systemd timer (see deploy/), NOT inside the web workers.

    python -m tools.backup_scheduler run-if-due   # every 10 min via timer; idempotent per slot
    python -m tools.backup_scheduler run-now      # one scheduled-kind backup immediately

A DB-backed lock ("backup-run") prevents overlap with panel-started backups and with other hosts.
"""

from __future__ import annotations

import argparse
import sys

from services import backup_service


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run-if-due", "run-now"])
    a = ap.parse_args(argv)
    if a.cmd == "run-if-due":
        r = backup_service.run_if_due()
        print(r)
        return 1 if r == "failed" else 0
    run_id = backup_service.new_run("scheduled", "scheduler")
    backup_service._run_backup_job(run_id, "scheduled", "scheduler")
    st = backup_service.job_status(run_id)
    print(st["status"], st.get("filename") or st.get("error") or "")
    return 0 if st["status"] == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
