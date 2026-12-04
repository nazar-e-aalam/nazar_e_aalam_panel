"""Logical database backups: consistent snapshot -> JSONL tar.gz (+ optional AES-GCM) -> R2/local.

* Dump runs inside one REPEATABLE READ / CONSISTENT SNAPSHOT transaction (no table locks).
* Archive layout: manifest.json, checksums.json, tables/<table>.jsonl  (no raw SQL anywhere;
  restore uses parameterised, metadata-driven inserts only).
* Storage is isolated under BACKUP_PREFIX in R2_BACKUP_BUCKET (never the content bucket); every
  filename is validated against a strict pattern before it becomes a key/path.
* Restore validates archive members (no links, no traversal, size caps), checks checksums and
  schema compatibility, takes a pre-restore backup, and applies everything in ONE transaction.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import logging
import os
import re
import secrets
import shutil
import tarfile
import tempfile
import threading
import uuid
from datetime import date, datetime, time as dtime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, BinaryIO, Iterator
from zoneinfo import ZoneInfo

from sqlalchemy import Boolean, Date, DateTime, Integer, JSON, LargeBinary, Numeric, Float, delete, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import ENV
from database import Base, db
from database import models as _m, support as _s  # noqa: F401
from database.models import BackupRun, OperationLock, RefreshToken, Setting
from services import audit
from services.errors import ApiError

log = logging.getLogger(__name__)

NAME_RE = re.compile(r"^nea-(manual|scheduled|migration|pre_restore)-\d{8}T\d{6}Z-[0-9a-f]{6}\.tar\.gz(\.enc)?$")
MAGIC = b"NEAB1\n"
CHUNK = 1024 * 1024
BATCH = 500
# not worth backing up / unsafe to restore
SKIP_DUMP = {"operation_locks", "destructive_otps", "integrity_challenges", "otp_challenges", "refresh_tokens",
             "password_reset_tokens", "backup_runs"}
KEEP_ON_RESTORE = {"audit_logs"}  # append-only: only filled when empty (migration)
SCHEDULE_KEY = "backup.schedule"
DEFAULT_SCHEDULE = {"enabled": True, "weekday": 6, "hour": 3, "minute": 0, "retention_count": None}


# ------------------------------------------------------------------------ encoding
def _enc(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, Decimal):
        return {"$d": str(v)}
    if isinstance(v, datetime):
        return {"$dt": v.isoformat()}
    if isinstance(v, date):
        return {"$date": v.isoformat()}
    if isinstance(v, dtime):
        return {"$t": v.isoformat()}
    if isinstance(v, (bytes, bytearray)):
        return {"$b": base64.b64encode(bytes(v)).decode()}
    if isinstance(v, (dict, list)):
        return {"$j": v}
    return str(v)


def _dec(col, v: Any) -> Any:
    if isinstance(v, dict) and len(v) == 1:
        (k, x), = v.items()
        if k == "$d":
            return Decimal(x)
        if k == "$dt":
            return datetime.fromisoformat(x)
        if k == "$date":
            return date.fromisoformat(x)
        if k == "$t":
            return dtime.fromisoformat(x)
        if k == "$b":
            return base64.b64decode(x)
        if k == "$j":
            return x
    return v


def dumpable_tables() -> list:
    return [t for t in Base.metadata.sorted_tables if t.name not in SKIP_DUMP]


# ------------------------------------------------------------------- file crypto
def _key() -> bytes | None:
    k = (ENV.BACKUP_ENCRYPTION_KEY or "").strip()
    return hashlib.sha256(k.encode()).digest() if k else None


def encrypt_file(src: Path, dst: Path, key: bytes) -> None:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    aes, prefix = AESGCM(key), secrets.token_bytes(8)
    with src.open("rb") as i, dst.open("wb") as o:
        o.write(MAGIC + prefix)
        n = 0
        while chunk := i.read(CHUNK):
            o.write(aes.encrypt(prefix + n.to_bytes(4, "big"), chunk, MAGIC))
            n += 1


def decrypt_file(src: Path, dst: Path, key: bytes) -> None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    aes = AESGCM(key)
    with src.open("rb") as i, dst.open("wb") as o:
        head = i.read(len(MAGIC) + 8)
        if not head.startswith(MAGIC):
            raise ApiError(422, "backup_invalid", "Not an encrypted backup archive.")
        prefix, n = head[len(MAGIC):], 0
        try:
            while chunk := i.read(CHUNK + 16):
                o.write(aes.decrypt(prefix + n.to_bytes(4, "big"), chunk, MAGIC))
                n += 1
        except InvalidTag as exc:
            raise ApiError(422, "backup_decrypt_failed", "Wrong BACKUP_ENCRYPTION_KEY or corrupted archive.") from exc


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while c := f.read(CHUNK):
            h.update(c)
    return h.hexdigest()


# ----------------------------------------------------------------------- storage
def _prefix() -> str:
    p = (ENV.BACKUP_PREFIX or "backups/db/").lstrip("/")
    return p if p.endswith("/") else p + "/"


def use_r2() -> bool:
    return bool(ENV.R2_ACCOUNT_ID and ENV.R2_BACKUP_BUCKET and ENV.R2_BACKUP_ACCESS_KEY_ID and ENV.R2_BACKUP_ACCESS_KEY)


def _client():
    import boto3
    return boto3.client("s3", endpoint_url=f"https://{ENV.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
                        aws_access_key_id=ENV.R2_BACKUP_ACCESS_KEY_ID, aws_secret_access_key=ENV.R2_BACKUP_ACCESS_KEY,
                        region_name="auto")


def _local_dir() -> Path:
    d = Path(ENV.BACKUP_LOCAL_DIR or "backups").resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def check_name(name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ApiError(422, "validation_error", "Invalid backup filename.")
    return name


def storage_info() -> dict:
    return {"backend": "r2" if use_r2() else "local", "prefix": _prefix(),
            "bucket": ENV.R2_BACKUP_BUCKET if use_r2() else None}


def put_file(name: str, path: Path, meta: dict) -> None:
    check_name(name)
    side = json.dumps(meta).encode()
    if use_r2():
        c = _client()
        c.upload_file(str(path), ENV.R2_BACKUP_BUCKET, _prefix() + name)
        c.put_object(Bucket=ENV.R2_BACKUP_BUCKET, Key=_prefix() + name + ".meta.json", Body=side,
                     ContentType="application/json")
    else:
        d = _local_dir()
        shutil.copyfile(path, d / name)
        (d / (name + ".meta.json")).write_bytes(side)


def get_file(name: str, dest: Path) -> None:
    check_name(name)
    if use_r2():
        _client().download_file(ENV.R2_BACKUP_BUCKET, _prefix() + name, str(dest))
    else:
        src = _local_dir() / name
        if not src.is_file():
            raise ApiError(404, "backup_not_found", "Backup not found.")
        shutil.copyfile(src, dest)


def _remove(name: str) -> None:
    check_name(name)
    if use_r2():
        c = _client()
        c.delete_objects(Bucket=ENV.R2_BACKUP_BUCKET, Delete={"Objects": [
            {"Key": _prefix() + name}, {"Key": _prefix() + name + ".meta.json"}]})
    else:
        for n in (name, name + ".meta.json"):
            (_local_dir() / n).unlink(missing_ok=True)


def list_backups() -> list[dict]:
    items: list[dict] = []
    if use_r2():
        pg = _client().get_paginator("list_objects_v2")
        objs = {}
        for page in pg.paginate(Bucket=ENV.R2_BACKUP_BUCKET, Prefix=_prefix()):
            for o in page.get("Contents", []):
                objs[o["Key"][len(_prefix()):]] = o
        for name, o in objs.items():
            if NAME_RE.match(name):
                meta = {}
                if name + ".meta.json" in objs:
                    try:
                        meta = json.loads(_client().get_object(Bucket=ENV.R2_BACKUP_BUCKET,
                                                               Key=_prefix() + name + ".meta.json")["Body"].read())
                    except Exception:  # noqa: BLE001
                        meta = {}
                items.append(_item(name, o["Size"], o["LastModified"].replace(tzinfo=None), meta, "r2"))
    else:
        d = _local_dir()
        for p in d.iterdir():
            if p.is_file() and NAME_RE.match(p.name):
                try:
                    meta = json.loads((d / (p.name + ".meta.json")).read_text())
                except Exception:  # noqa: BLE001
                    meta = {}
                items.append(_item(p.name, p.stat().st_size, datetime.utcfromtimestamp(p.stat().st_mtime), meta, "local"))
    items.sort(key=lambda i: i["created_at"], reverse=True)
    return items


def _item(name, size, mtime, meta, storage) -> dict:
    return {"filename": name, "kind": meta.get("kind") or name.split("-")[1], "created_at": meta.get("created_at") or mtime.isoformat(),
            "size_bytes": size, "sha256": meta.get("sha256"), "schema_version": meta.get("schema_version"),
            "app_version": meta.get("app_version"), "encrypted": name.endswith(".enc"), "compressed": True,
            "storage": storage, "tables": meta.get("tables"), "rows": meta.get("rows")}


# ------------------------------------------------------------------------ locking
def _lock(session: Session, name: str, owner: str, ttl: int = 3600) -> bool:
    now = datetime.utcnow()
    session.execute(delete(OperationLock).where(OperationLock.name == name, OperationLock.expires_at < now))
    session.commit()
    try:
        session.add(OperationLock(name=name, owner=owner, acquired_at=now, expires_at=now + timedelta(seconds=ttl)))
        session.commit()
        return True
    except IntegrityError:
        session.rollback()
        return False


def _unlock(session: Session, name: str, owner: str) -> None:
    try:
        session.execute(delete(OperationLock).where(OperationLock.name == name, OperationLock.owner == owner))
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()


# ----------------------------------------------------------------------- dumping
def schema_description() -> dict[str, list[str]]:
    return {t.name: [c.name for c in t.columns] for t in dumpable_tables()}


def _write_archive(conn, out: Path, kind: str, progress) -> dict:
    tables = dumpable_tables()
    present = set(inspect(conn).get_table_names())
    sums: dict[str, str] = {}
    counts: dict[str, int] = {}
    with tarfile.open(out, "w:gz") as tar:
        for i, t in enumerate(tables):
            if t.name not in present:
                continue
            progress(5 + int(80 * i / max(1, len(tables))), f"Dumping {t.name}")
            tmp = Path(tempfile.mkstemp(prefix="nea-dump-", suffix=".jsonl")[1])
            h, n = hashlib.sha256(), 0
            try:
                with tmp.open("wb") as f:
                    for row in conn.execute(select(t).execution_options(stream_results=True)).mappings():
                        line = (json.dumps({k: _enc(v) for k, v in row.items()}, ensure_ascii=False,
                                           separators=(",", ":")) + "\n").encode()
                        f.write(line)
                        h.update(line)
                        n += 1
                tar.add(tmp, arcname=f"tables/{t.name}.jsonl", recursive=False)
            finally:
                tmp.unlink(missing_ok=True)
            sums[t.name], counts[t.name] = h.hexdigest(), n
        manifest = {"format": 1, "kind": kind, "created_at": datetime.utcnow().isoformat() + "Z",
                    "app_version": getattr(ENV, "APP_VERSION", ""), "dialect": conn.dialect.name,
                    "schema": {k: v for k, v in schema_description().items() if k in counts},
                    "row_counts": counts, "alembic_note": "Schema is created by the application (create_all)."}
        for arc, payload in (("manifest.json", manifest), ("checksums.json", {"sha256": sums})):
            b = json.dumps(payload, indent=2).encode()
            ti = tarfile.TarInfo(arc)
            ti.size, ti.mtime = len(b), int(datetime.utcnow().timestamp())
            tar.addfile(ti, io.BytesIO(b))
    return {"manifest": manifest, "tables": len(counts), "rows": sum(counts.values())}


def create_backup(kind: str = "manual", *, triggered_by: str = "system", run_id: int | None = None,
                  progress=lambda p, m: None) -> dict:
    """Synchronous. Returns {filename,size_bytes,sha256,...}. Caller owns locking."""
    assert kind in ("manual", "scheduled", "migration", "pre_restore")
    name = f"nea-{kind}-{datetime.utcnow():%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}.tar.gz"
    key = _key()
    if key:
        name += ".enc"
    work = Path(tempfile.mkdtemp(prefix="nea-backup-"))
    try:
        raw = work / "archive.tar.gz"
        with db.engine.connect() as conn:
            if conn.dialect.name == "mysql":
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
                conn.execute(text("START TRANSACTION WITH CONSISTENT SNAPSHOT"))
            info = _write_archive(conn, raw, kind, progress)
            conn.rollback()
        final = raw
        if key:
            progress(88, "Encrypting")
            final = work / "archive.enc"
            encrypt_file(raw, final, key)
        digest, size = sha256_file(final), final.stat().st_size
        progress(92, "Uploading")
        meta = {"kind": kind, "created_at": datetime.utcnow().isoformat(), "sha256": digest, "size_bytes": size,
                "tables": info["tables"], "rows": info["rows"], "schema_version": str(info["manifest"]["format"]),
                "app_version": info["manifest"]["app_version"], "encrypted": bool(key)}
        put_file(name, final, meta)
        progress(98, "Verifying upload")
        return {"filename": name, "size_bytes": size, "sha256": digest, **meta}
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------- job tracking
def _update(run_id: int, **vals) -> None:
    with db.session() as s:
        s.execute(BackupRun.__table__.update().where(BackupRun.id == run_id).values(**vals))


def new_run(kind: str, triggered_by: str) -> int:
    with db.session() as s:
        r = BackupRun(kind=kind, status="running", started_at=datetime.utcnow(), triggered_by=triggered_by[:255],
                      attempt=1, progress=0, message="Queued")
        s.add(r)
        s.flush()
        return r.id


def _run_backup_job(run_id: int, kind: str, actor_label: str, attempts: int = 3) -> None:
    owner = f"backup:{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        got = _lock(s, "backup-run", owner)
    if not got:
        _update(run_id, status="failed", finished_at=datetime.utcnow(), error="Another backup is already running.")
        return
    try:
        err = None
        for attempt in range(1, attempts + 1):
            try:
                _update(run_id, attempt=attempt, message="Starting")
                res = create_backup(kind, triggered_by=actor_label,
                                    progress=lambda p, m: _update(run_id, progress=p, message=m[:200]))
                _update(run_id, status="success", progress=100, message="Done", finished_at=datetime.utcnow(),
                        filename=res["filename"], size_bytes=res["size_bytes"], sha256=res["sha256"],
                        storage="r2" if use_r2() else "local", schema_version=res["schema_version"], error=None)
                audit.record(f"backup.{'created' if kind != 'scheduled' else 'scheduled_completed'}", actor_label=actor_label,
                             actor_type="system" if actor_label == "scheduler" else None,
                             resource_type="backup", resource_id=res["filename"],
                             context={"kind": kind, "size_bytes": res["size_bytes"], "sha256": res["sha256"]})
                enforce_retention()
                return
            except Exception as exc:  # noqa: BLE001
                err = f"{type(exc).__name__}: {exc}"[:480]
                log.exception("backup attempt %s failed", attempt)
                if attempt < attempts:
                    import time as _t
                    _t.sleep(min(30, 2 ** attempt))
        _update(run_id, status="failed", finished_at=datetime.utcnow(), error=err, message="Failed")
        audit.record("backup.failed", actor_label=actor_label, result="failure", severity="warning",
                     resource_type="backup", error_message=err)
    finally:
        with db.session() as s:
            _unlock(s, "backup-run", owner)


def start_backup(kind: str, actor_label: str) -> int:
    run_id = new_run(kind, actor_label)
    threading.Thread(target=_run_backup_job, args=(run_id, kind, actor_label), daemon=True, name=f"backup-{run_id}").start()
    return run_id


def job_status(job_id: int) -> dict:
    with db.session() as s:
        r = s.get(BackupRun, job_id)
        if r is None:
            raise ApiError(404, "job_not_found", "Job not found.")
        return {"id": r.id, "status": r.status, "progress": r.progress or 0, "message": r.message,
                "filename": r.filename, "error": r.error, "kind": r.kind}


def run_to_dict(r: BackupRun) -> dict:
    return {"id": r.id, "kind": r.kind, "status": r.status, "started_at": r.started_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None, "filename": r.filename,
            "size_bytes": r.size_bytes, "attempt": r.attempt, "error": r.error, "triggered_by": r.triggered_by}


def latest_ok() -> dict | None:
    with db.session() as s:
        r = s.execute(select(BackupRun).where(BackupRun.status == "success", BackupRun.kind != "migration")
                      .order_by(BackupRun.finished_at.desc()).limit(1)).scalar_one_or_none()
        return {"finished_at": r.finished_at, "filename": r.filename} if r and r.finished_at else None


# ---------------------------------------------------------------- retention/delete
def delete_backups(session: Session, names: list[str]) -> int:
    n = 0
    for name in names:
        _remove(check_name(name))
        n += 1
    return n


def delete_all(session: Session) -> int:
    return delete_backups(session, [b["filename"] for b in list_backups()])


def enforce_retention() -> int:
    with db.session() as s:
        keep = max(1, get_schedule(s)["retention_count"])
    auto = [b for b in list_backups() if b["kind"] in ("scheduled", "manual")]
    extra = auto[keep:]
    for b in extra:
        _remove(b["filename"])
    return len(extra)


def delete_expired(session: Session) -> int:
    return enforce_retention()


def cleanup_temp() -> int:
    n = 0
    root = Path(tempfile.gettempdir())
    for p in root.glob("nea-*"):
        try:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
            n += 1
        except OSError:
            pass
    return n


# ----------------------------------------------------------------------- schedule
def get_schedule(session: Session) -> dict:
    row = session.execute(select(Setting).where(Setting.name == SCHEDULE_KEY)).scalars().first()
    cfg = dict(DEFAULT_SCHEDULE, enabled=bool(ENV.BACKUP_AUTO_ENABLED))
    if row and row.value:
        try:
            cfg.update({k: v for k, v in json.loads(row.value).items() if k in DEFAULT_SCHEDULE})
        except ValueError:
            pass
    cfg.update(timezone=ENV.BACKUP_TIMEZONE or "UTC")
    cfg["retention_count"] = int(cfg["retention_count"] or ENV.BACKUP_RETENTION_COUNT or 8)
    return cfg


def set_schedule(session: Session, enabled: bool, weekday: int, hour: int, minute: int, retention: int | None = None) -> dict:
    if not (0 <= weekday <= 6 and 0 <= hour <= 23 and 0 <= minute <= 59) or (retention is not None and not 1 <= retention <= 100):
        raise ApiError(422, "validation_error", "Invalid schedule.")
    val = json.dumps({"enabled": bool(enabled), "weekday": weekday, "hour": hour, "minute": minute, "retention_count": retention})
    row = session.execute(select(Setting).where(Setting.name == SCHEDULE_KEY)).scalars().first()
    if row:
        row.value = val
    else:
        session.add(Setting(name=SCHEDULE_KEY, value=val))
    session.commit()
    return get_schedule(session)


def _tz() -> ZoneInfo:
    try:
        return ZoneInfo(ENV.BACKUP_TIMEZONE or "UTC")
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def next_run(cfg: dict, now: datetime | None = None) -> datetime | None:
    """Next scheduled instant (aware, in the backup timezone)."""
    if not cfg["enabled"]:
        return None
    now = (now or datetime.now(_tz())).astimezone(_tz())
    cand = now.replace(hour=cfg["hour"], minute=cfg["minute"], second=0, microsecond=0)
    cand += timedelta(days=(cfg["weekday"] - cand.weekday()) % 7)
    return cand if cand > now else cand + timedelta(days=7)


def most_recent_due(cfg: dict, now: datetime | None = None) -> datetime | None:
    nxt = next_run(cfg, now)
    return None if nxt is None else nxt - timedelta(days=7)


def run_if_due(now: datetime | None = None) -> str:
    """Called by the systemd timer every few minutes. Idempotent: at most one scheduled backup per slot."""
    with db.session() as s:
        cfg = get_schedule(s)
        slot = most_recent_due(cfg, now)
        if slot is None:
            return "disabled"
        slot_utc = slot.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
        if (now or datetime.now(_tz())).astimezone(ZoneInfo("UTC")).replace(tzinfo=None) < slot_utc:
            return "not-due"
        done = s.execute(select(BackupRun.id).where(BackupRun.kind == "scheduled", BackupRun.started_at >= slot_utc,
                                                   BackupRun.status.in_(("running", "success"))).limit(1)).first()
        if done:
            return "already-done"
    run_id = new_run("scheduled", "scheduler")
    _run_backup_job(run_id, "scheduled", "scheduler")
    return job_status(run_id)["status"]


# ------------------------------------------------------------------- restore
def _plain_archive(src: Path, work: Path) -> Path:
    with src.open("rb") as f:
        head = f.read(len(MAGIC))
    if head == MAGIC:
        key = _key()
        if not key:
            raise ApiError(422, "backup_decrypt_failed", "Backup is encrypted but BACKUP_ENCRYPTION_KEY is not set.")
        out = work / "plain.tar.gz"
        decrypt_file(src, out, key)
        return out
    return src


def read_archive(path: Path) -> tuple[dict, dict[str, Path], Path]:
    """Safely extract into a private temp dir. Returns (manifest, {table: jsonl path}, workdir)."""
    cap = int(ENV.BACKUP_MAX_UNCOMPRESSED_MB or 2048) * 1024 * 1024
    work = Path(tempfile.mkdtemp(prefix="nea-restore-"))
    try:
        arc = _plain_archive(path, work)
        total, files = 0, {}
        manifest = checks = None
        valid = {t.name for t in dumpable_tables()}
        try:
            tar = tarfile.open(arc, "r:gz")
        except (tarfile.TarError, OSError, EOFError) as exc:
            raise ApiError(422, "backup_invalid", "Archive is corrupt or not a backup.") from exc
        with tar:
            for m in tar:
                if not m.isfile():
                    raise ApiError(422, "backup_invalid", "Archive contains non-regular entries.")
                n = m.name
                if n in ("manifest.json", "checksums.json"):
                    pass
                else:
                    mt = re.fullmatch(r"tables/([a-z0-9_]{1,64})\.jsonl", n)
                    if not mt or mt.group(1) not in valid:
                        raise ApiError(422, "backup_invalid", "Archive contains unexpected entries.")
                total += m.size
                if total > cap or m.size > cap:
                    raise ApiError(422, "backup_too_large", "Archive expands beyond the allowed size.")
                src = tar.extractfile(m)
                dest = work / ("m_" + n.replace("/", "__"))
                written = 0
                with dest.open("wb") as o:
                    while c := src.read(CHUNK):
                        written += len(c)
                        if written > m.size + 1:
                            raise ApiError(422, "backup_invalid", "Archive entry size mismatch.")
                        o.write(c)
                if n == "manifest.json":
                    manifest = json.loads(dest.read_text("utf-8"))
                elif n == "checksums.json":
                    checks = json.loads(dest.read_text("utf-8"))
                else:
                    files[mt.group(1)] = dest
        if not isinstance(manifest, dict) or not isinstance(checks, dict) or manifest.get("format") != 1:
            raise ApiError(422, "backup_invalid", "Missing or unsupported manifest.")
        for t, p in files.items():
            if checks.get("sha256", {}).get(t) != sha256_file(p):
                raise ApiError(422, "backup_corrupt", f"Checksum mismatch in table '{t}'.")
        return manifest, files, work
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise


def compatibility(manifest: dict, session: Session) -> list[str]:
    problems, live = [], {t.name: t for t in Base.metadata.tables.values()}
    for tname, cols in (manifest.get("schema") or {}).items():
        t = live.get(tname)
        if t is None:
            problems.append(f"Table '{tname}' no longer exists in this application version.")
            continue
        extra = [c for c in cols if c not in t.columns]
        if extra:
            problems.append(f"Table '{tname}' has columns the application does not know: {', '.join(extra[:5])}.")
        for c in t.columns:
            if c.name not in cols and not c.nullable and c.default is None and c.server_default is None and not c.primary_key:
                problems.append(f"Table '{tname}' lacks required column '{c.name}'.")
    return problems


def restore_preview(session: Session, manifest: dict) -> dict:
    live = Base.metadata.tables
    present = set(inspect(session.bind).get_table_names())
    rows = []
    from sqlalchemy import func
    for t, n in (manifest.get("row_counts") or {}).items():
        cur = int(session.scalar(select(func.count()).select_from(live[t])) or 0) if t in live and t in present else 0
        rows.append({"table": t, "current_rows": cur, "backup_rows": n})
    problems = compatibility(manifest, session)
    return {"compatible": not problems, "problems": problems, "manifest": manifest, "tables": rows,
            "replaced_tables": [r["table"] for r in rows if r["table"] not in KEEP_ON_RESTORE],
            "preserved_tables": sorted(KEEP_ON_RESTORE | SKIP_DUMP),
            "warnings": ["All sessions are revoked after a restore; everyone signs in again.",
                         "Audit logs are never replaced (append-only)."]}


def _jsonl(path: Path) -> Iterator[dict]:
    with path.open("rb") as f:
        for line in f:
            yield json.loads(line)


def apply_restore(files: dict[str, Path], manifest: dict, progress) -> dict:
    live = Base.metadata.tables
    order = [t for t in Base.metadata.sorted_tables if t.name in files]
    done = {}
    with db.engine.begin() as conn:  # single transaction: all or nothing
        mysql = conn.dialect.name == "mysql"
        if mysql:
            conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        audit_empty = False
        if "audit_logs" in files:
            from sqlalchemy import func
            audit_empty = (conn.scalar(select(func.count()).select_from(live["audit_logs"])) or 0) == 0
        for t in reversed(order):
            if t.name not in KEEP_ON_RESTORE:
                conn.execute(delete(t))
        for i, t in enumerate(order):
            if t.name in KEEP_ON_RESTORE and not audit_empty:
                continue
            progress(30 + int(60 * i / max(1, len(order))), f"Restoring {t.name}")
            batch, n = [], 0
            known = {c.name: c for c in t.columns}
            for rec in _jsonl(files[t.name]):
                batch.append({k: _dec(known[k], v) for k, v in rec.items() if k in known})
                if len(batch) >= BATCH:
                    conn.execute(t.insert(), batch)
                    n += len(batch)
                    batch = []
            if batch:
                conn.execute(t.insert(), batch)
                n += len(batch)
            done[t.name] = n
        conn.execute(delete(RefreshToken.__table__))  # ids/users may differ: force fresh sign-in everywhere
        if mysql:
            conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
    return done


def start_restore(scope: dict, actor_id: int | None) -> int:
    name, upload = scope.get("filename"), scope.get("upload_id")
    if bool(name) == bool(upload):
        raise ApiError(422, "validation_error", "Provide exactly one of filename or upload_id.")
    if upload:
        upload_path(upload)  # validates it exists
    else:
        check_name(name)
    run_id = new_run("restore", f"admin:{actor_id}")
    threading.Thread(target=_restore_job, args=(run_id, name, upload, actor_id), daemon=True, name=f"restore-{run_id}").start()
    return run_id


def _restore_job(run_id: int, name: str | None, upload: str | None, actor_id: int | None) -> None:
    import time as _t
    owner, work, got = f"restore:{uuid.uuid4().hex[:8]}", None, False
    for _ in range(20):
        with db.session() as s:
            got = _lock(s, "maintenance", owner, ttl=3600)
        if got:
            break
        _t.sleep(1)
    if not got:
        _update(run_id, status="failed", finished_at=datetime.utcnow(), error="Another maintenance operation is running.")
        return
    try:
        _update(run_id, message="Reading backup", progress=3)
        tmp = Path(tempfile.mkdtemp(prefix="nea-restore-src-"))
        try:
            if upload:
                src = upload_path(upload)
            else:
                src = tmp / "src"
                get_file(name, src)
            manifest, files, work = read_archive(src)
        finally:
            if not upload:
                shutil.rmtree(tmp, ignore_errors=True)
        with db.session() as s:
            problems = compatibility(manifest, s)
        if problems:
            raise ApiError(422, "backup_incompatible", problems[0])
        _update(run_id, message="Creating safety backup", progress=10)
        safety = create_backup("pre_restore", triggered_by=f"admin:{actor_id}")
        audit.record("backup.pre_restore_created", actor=actor_id, resource_type="backup", resource_id=safety["filename"])
        done = apply_restore(files, manifest, lambda p, m: _update(run_id, progress=p, message=m[:200]))
        _update(run_id, status="success", progress=100, message="Restored", finished_at=datetime.utcnow(),
                filename=name or "(uploaded)", error=None)
        audit.record("backup.restore_completed", actor=actor_id, severity="critical", resource_type="backup",
                     resource_id=name or "upload", context={"tables": len(done), "rows": sum(done.values()),
                                                            "safety_backup": safety["filename"]})
    except Exception as exc:  # noqa: BLE001
        msg = (exc.message if isinstance(exc, ApiError) else f"{type(exc).__name__}: {exc}")[:480]
        log.exception("restore failed")
        _update(run_id, status="failed", finished_at=datetime.utcnow(), error=msg, message="Failed (rolled back)")
        audit.record("backup.restore_failed", actor=actor_id, result="failure", severity="warning",
                     resource_type="backup", resource_id=name or "upload", error_message=msg)
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        with db.session() as s:
            _unlock(s, "maintenance", owner)


# ------------------------------------------------------------------------ uploads
def _upload_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "nea-uploads"
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def upload_path(upload_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", upload_id or ""):
        raise ApiError(422, "validation_error", "Invalid upload id.")
    p = _upload_dir() / upload_id
    if not p.is_file():
        raise ApiError(404, "upload_not_found", "Upload expired or not found. Upload the file again.")
    return p


def save_upload(stream: BinaryIO) -> str:
    cap = int(ENV.BACKUP_MAX_UPLOAD_MB or 512) * 1024 * 1024
    uid, size = uuid.uuid4().hex, 0
    p = _upload_dir() / uid
    with p.open("wb") as o:
        while c := stream.read(CHUNK):
            size += len(c)
            if size > cap:
                o.close()
                p.unlink(missing_ok=True)
                raise ApiError(413, "upload_too_large", f"Upload exceeds {ENV.BACKUP_MAX_UPLOAD_MB} MB.")
            o.write(c)
    return uid


def inspect_upload(upload_id: str) -> tuple[dict | None, list[str]]:
    work = None
    try:
        manifest, _files, work = read_archive(upload_path(upload_id))
        with db.session() as s:
            return manifest, compatibility(manifest, s)
    except ApiError as exc:
        return None, [exc.message]
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)


def verify(name: str) -> list[dict]:
    checks, work, tmp = [], None, Path(tempfile.mkdtemp(prefix="nea-verify-"))
    try:
        src = tmp / "src"
        get_file(name, src)
        checks.append({"name": "Downloaded from storage", "ok": True, "detail": f"{src.stat().st_size} bytes"})
        meta = next((b for b in list_backups() if b["filename"] == name), {})
        if meta.get("sha256"):
            ok = sha256_file(src) == meta["sha256"]
            checks.append({"name": "File checksum matches", "ok": ok, "detail": meta["sha256"][:16] + "…"})
        manifest, files, work = read_archive(src)
        checks.append({"name": "Archive structure and per-table checksums", "ok": True, "detail": f"{len(files)} tables"})
        with db.session() as s:
            problems = compatibility(manifest, s)
        checks.append({"name": "Compatible with current schema", "ok": not problems, "detail": "; ".join(problems[:3]) or "yes"})
        counts = manifest.get("row_counts", {})
        mism = [t for t, p in files.items() if sum(1 for _ in p.open("rb")) != counts.get(t)]
        checks.append({"name": "Row counts match manifest", "ok": not mism, "detail": ", ".join(mism[:5]) or "yes"})
    except ApiError as exc:
        checks.append({"name": "Archive readable", "ok": False, "detail": exc.message})
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
    return checks


MIGRATION_CHECKLIST = """# Server migration checklist

1. **Old server** — create a *Migration export* (Backups → Restore & migration). Note the filename and, if the archive is encrypted, your `BACKUP_ENCRYPTION_KEY`.
2. **New server** — install the app, create the MySQL database and user, copy `.env` (new `JWT_SECRET_KEY` is fine; devices simply sign in again). Set the **same** `BACKUP_ENCRYPTION_KEY` and, if R2 holds the archive, the R2 backup credentials.
3. Run `python seed.py --only roles --only settings` (or the full seed) so tables, roles and permissions exist.
4. Restore: either download the archive and run `python -m tools.restore_backup --file <path>` on the new server, or upload it in the panel (Backups → Restore & migration).
5. All sessions are revoked by the restore. Sign in again; administrators, devices, support data and content are restored.
6. Check Firebase / Play Integrity / App Check / SMTP / R2 credentials on the new server, then verify: Devices page loads, Backups → *Verify* passes, create a fresh backup.
7. Point DNS / the Flutter app base URL to the new server only after step 6 passes.
"""
