"""
Unified, idempotent seeding.

Every dataset is a function(ctx) -> Report that runs inside ONE transaction (rolled back for
dry runs). Normal runs only INSERT what is missing: administrator-customised rows are never
overwritten unless `overwrite=True` is passed explicitly (CLI --overwrite / reset+reseed).
Nothing here invents religious content: rows come from seed_data/*.json and
tools.sync_quran only.
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from config import ENV
from database import Base, db
from security.permissions import DEFAULT_ROLES, PERMISSIONS, SUPER_ADMIN_ALIAS, SUPER_ADMIN_PERMISSIONS

log = logging.getLogger(__name__)
SEED_DIR = Path(__file__).resolve().parents[1] / "seed_data"


@dataclass
class Report:
    key: str
    created: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def asdict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class Ctx:
    session: Session
    dry_run: bool = False
    overwrite: bool = False
    options: dict[str, Any] = field(default_factory=dict)
    generated_admin_password: str | None = None


@dataclass
class Dataset:
    key: str
    label: str
    description: str
    run: Callable[[Ctx], Report]
    expected: Callable[[], int | None]
    present: Callable[[Session], int | None]
    default: bool = True
    destructive_reseed: bool = True  # included in "reset content & reseed"


# ----------------------------------------------------------------------------- datasets
def _roles(ctx: Ctx) -> Report:
    from database.models import Permission, Role

    r = Report("roles")
    s = ctx.session
    have = {p.name for p in s.scalars(select(Permission)).all()}
    for code in sorted(PERMISSIONS):
        if code not in have:
            s.add(Permission(name=code, group_name=code.split(":")[0]))
            r.notes.append(f"permission {code}")
    for d in DEFAULT_ROLES:
        row = s.scalar(select(Role).where(Role.alias == d["alias"]))
        if row is None:
            s.add(Role(**d))
            r.created += 1
        elif d["alias"] == SUPER_ADMIN_ALIAS:
            merged = sorted(set(row.permissions_json or []) | set(SUPER_ADMIN_PERMISSIONS))
            if merged != sorted(row.permissions_json or []):
                row.permissions_json = merged  # super admin must always hold every permission
                r.updated += 1
            else:
                r.skipped += 1
        elif not row.permissions_json or ctx.overwrite:
            row.permissions_json = d["permissions_json"]
            r.updated += 1
        else:
            r.skipped += 1  # customised role: leave alone
    s.flush()
    return r


def _admin(ctx: Ctx) -> Report:
    from database.models import Role, User
    from security.passwords import hash_password

    r = Report("admin")
    s = ctx.session
    email = ENV.INITIAL_ADMIN_EMAIL.lower().strip()
    role = s.scalar(select(Role).where(Role.alias == SUPER_ADMIN_ALIAS))
    user = s.scalar(select(User).where(User.email == email))
    if user is None:
        pw = ENV.INITIAL_ADMIN_PASSWORD
        if ENV.is_production() and pw in ("", "admin123"):
            raise RuntimeError("Refusing to create the bootstrap admin with an empty/default password in production")
        if not pw or pw == "admin123":
            pw = ctx.generated_admin_password = secrets.token_urlsafe(14)
        user = User(email=email, password=hash_password(pw), first_name=ENV.INITIAL_ADMIN_FIRST_NAME or None,
                    last_name=ENV.INITIAL_ADMIN_LAST_NAME or None, is_admin=True)
        s.add(user)
        s.flush()
        r.created += 1
    else:
        r.skipped += 1
    if role is not None and SUPER_ADMIN_ALIAS not in {x.alias for x in user.roles}:
        user.roles.append(role)
        r.updated += 1
    if not user.is_admin:
        user.is_admin = True
    return r


SETTING_DEFAULTS = {"company": "Nazar-e-Aalam", "2fa_enabled": "true"}  # both are read by existing code


def _settings(ctx: Ctx) -> Report:
    from database.models import Setting

    r = Report("settings")
    for name, value in SETTING_DEFAULTS.items():
        row = ctx.session.scalar(select(Setting).where(Setting.name == name, Setting.context == "app"))
        if row is None:
            ctx.session.add(Setting(name=name, value=value, context="app"))
            r.created += 1
        else:
            r.skipped += 1
    return r


def _reciters(ctx: Ctx) -> Report:
    from database.models import Reciter
    from tools.sync_quran import AYAH_COUNTS, RECITERS

    r = Report("reciters")
    if not ENV.R2_PUBLIC_BASE_URL:
        r.skipped = len(RECITERS)
        r.notes.append("R2_PUBLIC_BASE_URL not set; reciter URLs cannot be built")
        return r
    total = sum(AYAH_COUNTS)
    for position, (slug, info) in enumerate(RECITERS.items(), start=1):
        base = f"{ENV.R2_PUBLIC_BASE_URL.rstrip('/')}/reciters/{slug}/ayahs/"
        row = ctx.session.scalar(select(Reciter).where(Reciter.slug == slug))
        if row is None:
            ctx.session.add(Reciter(slug=slug, name=info["name"], position=position, bitrate=info["bitrate"],
                                    total_ayahs=total, base_ayah_url=base))
            r.created += 1
        elif ctx.overwrite:
            row.base_ayah_url, row.position = base, position
            r.updated += 1
        else:
            r.skipped += 1
    return r


def _dhikrs(ctx: Ctx) -> Report:
    from database.models import Dhikr
    from tools.seed_dhikr import FIELDS, LANGS, load

    r = Report("dhikrs")
    rows = load()
    existing = ctx.session.scalars(select(Dhikr)).all()
    index: dict[str, list[Any]] = {}
    for o in existing:
        index.setdefault((o.en_short_name or "").strip().casefold(), []).append(o)
    for row in rows:
        if any(not (row[f"{lang}_full_name"] or "").strip() for lang in LANGS):
            r.skipped += 1
            r.notes.append(f"{row['seed_key']}: incomplete source row, not imported")
            continue
        fields = {f: row[f].replace("\\n", "\n") if isinstance(row[f], str) else row[f] for f in FIELDS}
        matches = index.get(row["en_short_name"].strip().casefold(), [])
        if len(matches) > 1:
            r.failed += 1
            r.errors.append(f"{row['seed_key']}: {len(matches)} existing rows share this title")
        elif not matches:
            ctx.session.add(Dhikr(**fields))
            r.created += 1
        elif ctx.overwrite and any(getattr(matches[0], k) != v for k, v in fields.items()):
            for k, v in fields.items():
                setattr(matches[0], k, v)
            r.updated += 1
        else:
            r.skipped += 1
    ctx.session.flush()
    return r


def _masnoon(ctx: Ctx) -> Report:
    from database.models import DuaCategory, MasnoonDua
    from tools.seed_masnoon_duas import digest, load

    r = Report("masnoon-duas")
    cats, entries = load()
    s = ctx.session
    ids: dict[str, int] = {}
    for c in cats:
        fields = dict(position=c["order"], title=c["title"], description=c.get("description"))
        h = digest(fields)
        obj = s.scalar(select(DuaCategory).where(DuaCategory.slug == c["slug"]))
        if obj is None:
            obj = DuaCategory(slug=c["slug"], **fields, seed_hash=h)
            s.add(obj)
            s.flush()
            r.created += 1
        elif ctx.overwrite and obj.seed_hash != h:
            for k, v in fields.items():
                setattr(obj, k, v)
            obj.seed_hash = h
            r.updated += 1
        else:
            r.skipped += 1
        ids[c["slug"]] = obj.id
    for e in entries:
        fields = dict(category_id=ids[e["category_slug"]], position=e["entry_number"], title=e["title"], content=e)
        h = digest(fields)
        obj = s.scalar(select(MasnoonDua).where(MasnoonDua.seed_key == e["id"]))
        if obj is None:
            s.add(MasnoonDua(seed_key=e["id"], **fields, seed_hash=h))
            r.created += 1
        elif ctx.overwrite and obj.seed_hash != h:
            for k, v in fields.items():
                setattr(obj, k, v)
            obj.seed_hash = h
            r.updated += 1  # publication state is intentionally preserved
        else:
            r.skipped += 1
    s.flush()
    return r


def _prayer_times(ctx: Ctx) -> Report:
    from datetime import date

    from tools import cities
    from tools.seed_prayer_times import seed_city

    r = Report("prayer-times")
    if ctx.dry_run:
        r.notes.append("dry-run: prayer times are generated per city and not evaluated")
        return r
    year = int(ctx.options.get("year") or date.today().year)
    for key in cities.CITIES:
        res = seed_city(ctx.session, key, year, replace=ctx.overwrite)
        r.created += int(res.get("inserted", 0))
        r.skipped += int(res.get("skipped", 0))
    r.notes.append(f"year {year}")
    return r


# --------------------------------------------------------------------------- expectations
def _count(session: Session, model) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def _expected_dhikrs() -> int:
    return len(json.loads((SEED_DIR / "dhikr_seed.json").read_text(encoding="utf-8"))["dhikrs"])


def _expected_masnoon() -> int:
    return len(json.loads((SEED_DIR / "masnoon_duas_seed.json").read_text(encoding="utf-8"))["duas"])


def _expected_reciters() -> int:
    from tools.sync_quran import RECITERS

    return len(RECITERS)


def _registry() -> dict[str, Dataset]:
    from database.models import Dhikr, MasnoonDua, Reciter, Role, Setting, User

    return {d.key: d for d in [
        Dataset("roles", "Roles & permissions", "Permission catalog and default roles (Super Admin, Admin, Editor)",
                _roles, lambda: len(DEFAULT_ROLES), lambda s: _count(s, Role), destructive_reseed=False),
        Dataset("admin", "Bootstrap administrator", "Initial super administrator from INITIAL_ADMIN_* settings",
                _admin, lambda: 1, lambda s: int(s.scalar(select(func.count()).select_from(User).where(User.is_admin.is_(True))) or 0),
                destructive_reseed=False),
        Dataset("settings", "Application settings", "Default company name and 2FA flag", _settings,
                lambda: len(SETTING_DEFAULTS), lambda s: _count(s, Setting), destructive_reseed=False),
        Dataset("reciters", "Quran reciters", "Reciters registered with their R2 audio base URLs", _reciters,
                _expected_reciters, lambda s: _count(s, Reciter)),
        Dataset("dhikrs", "Dhikr (Durood) collection", "45 durood entries in six languages", _dhikrs,
                _expected_dhikrs, lambda s: _count(s, Dhikr)),
        Dataset("masnoon-duas", "Masnoon duas", "Dua categories and masnoon duas", _masnoon,
                _expected_masnoon, lambda s: _count(s, MasnoonDua)),
        Dataset("prayer-times", "Prayer times (opt-in)", "Calculated prayer times for configured cities (needs a year)",
                _prayer_times, lambda: None, lambda s: None, default=False),
    ]}


DEFAULT_ORDER = ["roles", "admin", "settings", "reciters", "dhikrs", "masnoon-duas"]
ALIASES = {"masnoon_duas": "masnoon-duas", "masnoon": "masnoon-duas", "dhikr": "dhikrs", "duas": "masnoon-duas",
           "prayer_times": "prayer-times"}


def normalise_keys(only: list[str] | None) -> list[str]:
    reg = _registry()
    if not only:
        return list(DEFAULT_ORDER)
    keys = [ALIASES.get(k, k) for k in only]
    bad = [k for k in keys if k not in reg]
    if bad:
        raise ValueError(f"Unknown dataset(s): {', '.join(bad)}. Valid: {', '.join(reg)}")
    return [k for k in list(reg) if k in keys]  # canonical dependency order


# ------------------------------------------------------------------------------- tables
def ensure_tables(dry_run: bool = False) -> Report:
    from database import models, support  # noqa: F401  (register every table)

    r = Report("tables")
    existing = set(inspect(db.engine).get_table_names())
    missing = [t for t in Base.metadata.tables if t not in existing]
    r.created, r.skipped = len(missing), len(existing)
    if missing:
        r.notes.append("missing: " + ", ".join(missing))
    if not dry_run and missing:
        Base.metadata.create_all(bind=db.engine)
    return r


# -------------------------------------------------------------------------------- run
def run_seed(only: list[str] | None = None, *, dry_run: bool = False, overwrite: bool = False,
             options: dict[str, Any] | None = None, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Run datasets in dependency order, one transaction each. A failure in one dataset rolls back
    only that dataset and is reported; the run continues and `ok` is False."""
    t0 = time.time()
    keys = normalise_keys(only)
    reg = _registry()
    note = progress or (lambda m: None)
    reports: list[Report] = []
    generated: str | None = None

    note("tables")
    tr = ensure_tables(dry_run)
    reports.append(tr)

    for key in keys:
        note(key)
        ctx = Ctx(session=db.SessionLocal(), dry_run=dry_run,
                  overwrite=overwrite, options=options or {})
        rep = Report(key)
        try:
            if dry_run and tr.created:
                rep.notes.append("tables are missing; dataset not evaluated in dry-run")
                rep.skipped = 0
            else:
                rep = reg[key].run(ctx)
            if dry_run:
                ctx.session.rollback()
            else:
                ctx.session.commit()
            generated = generated or ctx.generated_admin_password
        except Exception as exc:  # noqa: BLE001
            ctx.session.rollback()
            log.exception("seed dataset %s failed", key)
            rep = Report(key, failed=1, errors=[f"{type(exc).__name__}: {exc}"])
        finally:
            ctx.session.close()
        reports.append(rep)

    total = lambda a: sum(getattr(x, a) for x in reports)  # noqa: E731
    out = {
        "dry_run": dry_run, "ok": total("failed") == 0, "created": total("created"), "updated": total("updated"),
        "skipped": total("skipped"), "failed": total("failed"),
        "datasets": [x.asdict() for x in reports], "duration_ms": int((time.time() - t0) * 1000),
    }
    if generated:
        out["generated_admin_password"] = generated  # CLI prints it once; the API strips it
    return out


def validate() -> dict[str, Any]:
    """Compare what the sources promise with what the database holds."""
    reg = _registry()
    problems: list[str] = []
    rows = []
    with db.session() as s:
        for key in DEFAULT_ORDER:
            d = reg[key]
            try:
                exp, have = d.expected(), d.present(s)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{key}: {type(exc).__name__}: {exc}")
                rows.append({"key": key, "expected": None, "present": None, "ok": False})
                continue
            ok = have is not None and (exp is None or have >= exp)
            if key == "reciters" and not ENV.R2_PUBLIC_BASE_URL:
                ok = True
            if not ok:
                problems.append(f"{key}: expected at least {exp}, found {have}")
            rows.append({"key": key, "expected": exp, "present": have, "ok": ok})
    return {"ok": not problems, "problems": problems, "datasets": rows}


def dataset_catalog() -> list[dict[str, Any]]:
    reg = _registry()
    out = []
    with db.session() as s:
        for key, d in reg.items():
            try:
                present = d.present(s)
            except Exception:  # noqa: BLE001
                present = None
            out.append({"key": key, "label": d.label, "description": d.description,
                        "expected": d.expected(), "present": present, "default": d.default})
    return out


def reseed_keys() -> list[str]:
    return [k for k, d in _registry().items() if d.default and d.destructive_reseed]
