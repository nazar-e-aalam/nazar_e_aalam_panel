#!/usr/bin/env python3
"""
Unified database seeder.

  python seed.py                       # seed everything that is missing (safe, idempotent)
  python seed.py --dry-run             # show what would change; writes nothing
  python seed.py --validate            # compare expected datasets with the database
  python seed.py --only dhikrs         # one dataset (repeatable): roles admin settings reciters
  python seed.py --only masnoon-duas   #   dhikrs masnoon-duas prayer-times
  python seed.py --only prayer-times --year 2027
  python seed.py --overwrite           # ALSO overwrite seeded rows (never done on startup)
  python seed.py --list                # list datasets

Normal runs never overwrite administrator-customised content.
Exit status: 0 ok, 1 a dataset failed or validation found problems, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import json
import sys

from services import seeding


def _print_report(rep: dict) -> None:
    w = max(len(d["key"]) for d in rep["datasets"])
    print(f"\n{'DRY RUN — nothing was written' if rep['dry_run'] else 'Seed complete'}")
    print(f"{'dataset'.ljust(w)}  created  updated  skipped  failed")
    for d in rep["datasets"]:
        print(f"{d['key'].ljust(w)}  {d['created']:>7}  {d['updated']:>7}  {d['skipped']:>7}  {d['failed']:>6}")
        for n in d["notes"][:5]:
            print(f"{' ' * w}    · {n}")
        for e in d["errors"]:
            print(f"{' ' * w}    ✗ {e}")
    print(f"{'TOTAL'.ljust(w)}  {rep['created']:>7}  {rep['updated']:>7}  {rep['skipped']:>7}  {rep['failed']:>6}"
          f"   ({rep['duration_ms']} ms)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", action="append", metavar="DATASET")
    ap.add_argument("--overwrite", action="store_true", help="overwrite existing seeded rows (explicit opt-in)")
    ap.add_argument("--year", type=int, help="year for --only prayer-times")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    if args.list:
        for d in seeding.dataset_catalog():
            print(f"{d['key']:<14} expected={d['expected']!s:<5} present={d['present']!s:<5} {d['label']}")
        return 0
    if args.validate:
        res = seeding.validate()
        print(json.dumps(res, indent=2) if args.json else
              "\n".join(f"{'OK ' if d['ok'] else 'BAD'} {d['key']}: {d['present']}/{d['expected']}" for d in res["datasets"])
              + ("\n" + "\n".join(res["problems"]) if res["problems"] else ""))
        return 0 if res["ok"] else 1
    try:
        rep = seeding.run_seed(args.only, dry_run=args.dry_run, overwrite=args.overwrite,
                               options={"year": args.year}, progress=lambda k: print(f"→ {k}", file=sys.stderr))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        _print_report(rep)
        if rep.get("generated_admin_password"):
            print("\nBootstrap administrator created with a GENERATED password (shown once):\n"
                  f"  {rep['generated_admin_password']}\nChange it after first login, or set INITIAL_ADMIN_PASSWORD.")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
