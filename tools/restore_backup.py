"""CLI restore (works without the panel, e.g. on a freshly migrated server).

    python -m tools.restore_backup --file /path/nea-migration-....tar.gz[.enc] [--dry-run] --yes
    python -m tools.restore_backup --name nea-manual-....tar.gz --yes      # fetch from configured storage

Takes a pre-restore safety backup first (skip with --no-safety-backup on an empty target), validates
checksums and schema compatibility, applies everything in one transaction, revokes all sessions.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from database import db
from services import backup_service as bs
from services.errors import ApiError


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", type=Path)
    g.add_argument("--name")
    ap.add_argument("--dry-run", action="store_true", help="validate and show what would change")
    ap.add_argument("--yes", action="store_true", help="required to actually restore")
    ap.add_argument("--no-safety-backup", action="store_true")
    a = ap.parse_args(argv)
    tmp = Path(tempfile.mkdtemp(prefix="nea-cli-"))
    work = None
    try:
        if a.file:
            src = a.file
        else:
            src = tmp / "src"
            bs.get_file(bs.check_name(a.name), src)
        manifest, files, work = bs.read_archive(src)
        with db.session() as s:
            prev = bs.restore_preview(s, manifest)
        print(f"Backup created {manifest['created_at']} ({manifest.get('kind')}), {len(files)} tables")
        for r in prev["tables"]:
            print(f"  {r['table']:<32} current={r['current_rows']:<8} backup={r['backup_rows']}")
        if prev["problems"]:
            print("INCOMPATIBLE:\n  " + "\n  ".join(prev["problems"]))
            return 2
        if a.dry_run or not a.yes:
            print("\nDry run only. Re-run with --yes to restore." if not a.dry_run else "\nDry run complete.")
            return 0
        if not a.no_safety_backup:
            print("Creating safety backup ...")
            print("  ->", bs.create_backup("pre_restore", triggered_by="cli")["filename"])
        done = bs.apply_restore(files, manifest, lambda p, m: print(f"[{p:3d}%] {m}"))
        print(f"Restored {sum(done.values())} rows in {len(done)} tables. All sessions were revoked.")
        return 0
    except ApiError as exc:
        print("ERROR:", exc.message)
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if work:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
