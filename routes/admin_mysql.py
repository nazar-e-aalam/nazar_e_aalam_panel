"""MySQL administration workspace.

Safety model: table and column identifiers only ever come from SQLAlchemy metadata (the
application's own models) — user input is matched against that whitelist and never
concatenated into SQL. Values are always bound parameters. There is no raw-SQL endpoint.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import (
    JSON, Boolean, Date, DateTime, Float, Integer, Numeric, String, Table, Text, and_, asc, cast, desc, func,
    inspect, or_, select, text,
)
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from database import Base, db
from database import models as _models, support as _support  # noqa: F401  (register all tables)
from database.models import User
from dependencies.auth import require_permission
from services import audit
from services.errors import ApiError
from services.mysql_guard import FilterError, csv_safe, is_hidden_column, parse_filters, protection

router = APIRouter(prefix="/admin/mysql", tags=["admin-mysql"])

TEXT_PREVIEW = 400
MAX_EXPORT_ROWS = 50_000


# ------------------------------------------------------------------ metadata helpers
def _tables() -> dict[str, Table]:
    return dict(Base.metadata.tables)


def _get_table(name: str, *, allow_blocked: bool = False) -> Table:
    t = _tables().get(name)
    if t is None:
        raise ApiError(404, "table_not_found", "Table not found.")
    if not allow_blocked and protection(name, bool(t.primary_key.columns))[0] == "blocked":
        raise ApiError(403, "table_protected", "This table is not available in the workspace.")
    return t


def _visible_cols(t: Table) -> list:
    return [c for c in t.columns if not is_hidden_column(c.name)]


def _col_type(c) -> str:
    try:
        return str(c.type)
    except Exception:  # noqa: BLE001
        return type(c.type).__name__


def _jsonable(v: Any, *, full: bool) -> Any:
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray)):
        return f"[{len(v)} bytes]"
    if isinstance(v, (dict, list)):
        s = json.dumps(v, ensure_ascii=False)
        return v if full or len(s) <= TEXT_PREVIEW * 4 else s[:TEXT_PREVIEW] + "…"
    s = str(v)
    return s if full or len(s) <= TEXT_PREVIEW else s[:TEXT_PREVIEW] + "…"


def _coerce(col, value: Any) -> Any:
    """JSON value -> python value acceptable to the column type; raises ApiError on nonsense."""
    if value is None:
        if not col.nullable and col.default is None and col.server_default is None and not col.autoincrement:
            raise ApiError(422, "validation_error", f"'{col.name}' cannot be null.")
        return None
    typ = col.type
    try:
        if isinstance(typ, Boolean):
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            return bool(value)
        if isinstance(typ, Integer):
            return int(value)
        if isinstance(typ, (Float, Numeric)):
            return Decimal(str(value)) if isinstance(typ, Numeric) else float(value)
        if isinstance(typ, DateTime):
            return value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
        if isinstance(typ, Date):
            return date.fromisoformat(str(value)[:10])
        if isinstance(typ, JSON):
            return json.loads(value) if isinstance(value, str) else value
        if isinstance(typ, (String, Text)):
            s = str(value)
            length = getattr(typ, "length", None)
            if length and len(s) > length:
                raise ApiError(422, "validation_error", f"'{col.name}' exceeds {length} characters.")
            return s
    except ApiError:
        raise
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise ApiError(422, "validation_error", f"Invalid value for '{col.name}'.") from exc
    return value


def _pk_where(t: Table, key: dict[str, Any]):
    pk = [c for c in t.primary_key.columns]
    if not pk:
        raise ApiError(403, "table_protected", "Table has no primary key.")
    if set(key) != {c.name for c in pk}:
        raise ApiError(422, "validation_error", "Key must contain exactly the primary key columns.")
    return and_(*[c == _coerce(c, key[c.name]) for c in pk])


def _writable(name: str, t: Table) -> None:
    level, reason = protection(name, bool(t.primary_key.columns))
    if level in ("blocked", "readonly"):
        raise ApiError(403, "table_protected", reason or "This table is read-only here.")


def _is_mysql(session: Session) -> bool:
    return session.bind.dialect.name == "mysql"


def _stats(session: Session) -> dict[str, dict[str, Any]]:
    if not _is_mysql(session):
        return {}
    rows = session.execute(text(
        "SELECT table_name, table_rows, data_length, index_length, engine FROM information_schema.tables "
        "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE'")).all()
    return {r[0]: {"rows": int(r[1] or 0), "data": int(r[2] or 0), "index": int(r[3] or 0), "engine": r[4]} for r in rows}


def _summary(session: Session) -> list[dict[str, Any]]:
    stats = _stats(session)
    existing = set(inspect(session.bind).get_table_names())
    out = []
    for name, t in sorted(_tables().items()):
        if name not in existing:
            continue
        level, reason = protection(name, bool(t.primary_key.columns))
        if level == "blocked":
            continue
        st = stats.get(name, {})
        rows, exact = st.get("rows"), False
        if rows is None or rows < 2000:  # small tables: an exact count is cheap
            rows, exact = int(session.scalar(select(func.count()).select_from(t)) or 0), True
        out.append({"name": name, "rows": rows, "rows_exact": exact, "data_bytes": st.get("data", 0),
                    "index_bytes": st.get("index", 0), "engine": st.get("engine"), "protection": level,
                    "protection_reason": reason})
    return out


# ------------------------------------------------------------------------- overview
@router.get("/overview")
def overview(_: object = Depends(require_permission("mysql:read")), session: Session = Depends(db.get_db)) -> dict:
    connected, version, dbname = True, None, None
    health: dict[str, Any] = {}
    try:
        session.execute(text("SELECT 1"))
        version = session.scalar(text("SELECT VERSION()"))
        if _is_mysql(session):
            dbname = session.scalar(text("SELECT DATABASE()"))
            wanted = {"Uptime": "uptime_seconds", "Threads_connected": "threads_connected", "Slow_queries": "slow_queries"}
            for k, v in session.execute(text("SHOW GLOBAL STATUS WHERE Variable_name IN ('Uptime','Threads_connected','Slow_queries')")).all():
                health[wanted[k]] = int(v)
            row = session.execute(text("SHOW VARIABLES WHERE Variable_name IN ('max_connections','innodb_buffer_pool_size')")).all()
            for k, v in row:
                health["max_connections" if k == "max_connections" else "innodb_buffer_pool_bytes"] = int(v)
        else:
            dbname = str(session.bind.url.database)
    except DBAPIError:
        connected = False
    tables = _summary(session) if connected else []
    return {"database": dbname, "engine": session.bind.dialect.name.upper() if not _is_mysql(session) else "MySQL",
            "version": version, "connected": connected, "table_count": len(tables),
            "size_bytes": sum(t["data_bytes"] + t["index_bytes"] for t in tables),
            "data_bytes": sum(t["data_bytes"] for t in tables), "index_bytes": sum(t["index_bytes"] for t in tables),
            "health": health, "tables": tables,
            "notes": ["Row counts for large tables are estimates from information_schema."]}


@router.get("/tables")
def list_tables(_: object = Depends(require_permission("mysql:read")), session: Session = Depends(db.get_db)) -> list:
    return _summary(session)


# ------------------------------------------------------------------------ structure
@router.get("/tables/{table}/structure")
def structure(table: str, _: object = Depends(require_permission("mysql:read")),
              session: Session = Depends(db.get_db)) -> dict:
    t = _get_table(table)
    insp = inspect(session.bind)
    if table not in insp.get_table_names():
        raise ApiError(404, "table_not_found", "Table does not exist in the database yet.")
    pk = [c.name for c in t.primary_key.columns]
    uniques = [{"name": u.get("name"), "columns": u["column_names"]} for u in insp.get_unique_constraints(table)]
    single_unique = {c for u in uniques if len(u["columns"]) == 1 for c in u["columns"]}
    cols = []
    for c in t.columns:
        cols.append({"name": c.name, "type": _col_type(c), "nullable": bool(c.nullable),
                     "default": None if c.server_default is None else str(getattr(c.server_default, "arg", c.server_default)),
                     "primary_key": c.primary_key, "auto_increment": c.autoincrement is True or (c.primary_key and c.autoincrement == "auto" and isinstance(c.type, Integer)),
                     "unique": bool(c.unique) or c.name in single_unique, "hidden": is_hidden_column(c.name),
                     "generated": c.computed is not None})
    fks = [{"name": f.get("name"), "columns": f["constrained_columns"], "ref_table": f["referred_table"],
            "ref_columns": f["referred_columns"], "on_delete": (f.get("options") or {}).get("ondelete")}
           for f in insp.get_foreign_keys(table)]
    indexes = [{"name": i["name"], "columns": [c for c in i["column_names"] if c], "unique": bool(i.get("unique"))}
               for i in insp.get_indexes(table)]
    referenced_by = []
    for other in insp.get_table_names():
        if other == table or protection(other)[0] == "blocked":
            continue
        for f in insp.get_foreign_keys(other):
            if f["referred_table"] == table:
                referenced_by.append({"table": other, "columns": f["constrained_columns"], "ref_columns": f["referred_columns"]})
    level, reason = protection(table, bool(pk))
    create_sql = None
    if _is_mysql(session):
        row = session.execute(text(f"SHOW CREATE TABLE `{t.name}`")).first()  # name comes from metadata, not input
        create_sql = row[1] if row else None
    return {"name": table, "engine": _stats(session).get(table, {}).get("engine"), "columns": cols, "primary_key": pk,
            "foreign_keys": fks, "unique_constraints": uniques, "indexes": indexes, "referenced_by": referenced_by,
            "protection": {"level": level, "reason": reason}, "create_sql": create_sql}


# ---------------------------------------------------------------------------- rows
def _build_query(t: Table, search, filters, sort, order, columns):
    visible = _visible_cols(t)
    names = {c.name for c in visible}
    try:
        flt = parse_filters(filters, names)
    except FilterError as exc:
        raise ApiError(422, "validation_error", str(exc)) from exc
    sel = visible
    if columns:
        want = [c.strip() for c in columns.split(",") if c.strip()]
        bad = [c for c in want if c not in names]
        if bad:
            raise ApiError(422, "validation_error", f"Unknown or hidden column '{bad[0][:40]}'")
        sel = [t.c[c] for c in want]
    conds = []
    for col, op, val in flt:
        c = t.c[col]
        if op == "null":
            conds.append(c.is_(None))
        elif op == "notnull":
            conds.append(c.is_not(None))
        elif op == "like":
            conds.append(cast(c, String).like(f"%{val}%"))
        else:
            v = _coerce(c, val)
            conds.append({"eq": c == v, "ne": c != v, "lt": c < v, "lte": c <= v, "gt": c > v, "gte": c >= v}[op])
    if search:
        like = f"%{search.strip()}%"
        txt = [cast(c, String).like(like) for c in visible if isinstance(c.type, (String, Text, Integer))]
        if txt:
            conds.append(or_(*txt))
    where = and_(*conds) if conds else True
    if sort:
        if sort not in names:
            raise ApiError(422, "validation_error", "Unknown sort column.")
        order_cols = [(desc if order == "desc" else asc)(t.c[sort])]
    else:
        order_cols = [desc(c) for c in t.primary_key.columns] or []
    return sel, where, order_cols


@router.get("/tables/{table}/rows")
def rows(table: str, _: object = Depends(require_permission("mysql:read")), session: Session = Depends(db.get_db),
         skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), search: str | None = Query(None, max_length=120),
         sort: str | None = Query(None, max_length=64), order: Literal["asc", "desc"] = "desc",
         columns: str | None = Query(None, max_length=1000), f: list[str] = Query(default=[])) -> dict:
    t = _get_table(table)
    sel, where, order_cols = _build_query(t, search, f, sort, order, columns)
    total = int(session.scalar(select(func.count()).select_from(t).where(where)) or 0)
    res = session.execute(select(*sel).where(where).order_by(*order_cols).offset(skip).limit(limit)).mappings().all()
    level, _r = protection(table, bool(t.primary_key.columns))
    pk = [c.name for c in t.primary_key.columns]
    return {"columns": [{"name": c.name, "type": _col_type(c)} for c in sel],
            "rows": [{k: _jsonable(v, full=False) for k, v in r.items()} for r in res],
            "total": total, "total_exact": True, "primary_key": pk,
            "hidden_columns": [c.name for c in t.columns if is_hidden_column(c.name)],
            "editable": level == "none", "deletable": level == "none"}


@router.get("/tables/{table}/record")
def record(table: str, key: str = Query(..., max_length=1000), _: object = Depends(require_permission("mysql:read")),
           session: Session = Depends(db.get_db)) -> dict:
    t = _get_table(table)
    try:
        k = json.loads(key)
        assert isinstance(k, dict)
    except (ValueError, AssertionError) as exc:
        raise ApiError(422, "validation_error", "key must be a JSON object.") from exc
    row = session.execute(select(*_visible_cols(t)).where(_pk_where(t, k))).mappings().first()
    if row is None:
        raise ApiError(404, "record_not_found", "Record not found.")
    return {"record": {c: _jsonable(v, full=True) for c, v in row.items()}}


# --------------------------------------------------------------------------- writes
class InsertBody(BaseModel):
    values: dict[str, Any]


class UpdateBody(BaseModel):
    key: dict[str, Any]
    values: dict[str, Any]


class KeyBody(BaseModel):
    key: dict[str, Any]


class BulkDeleteBody(BaseModel):
    keys: list[dict[str, Any]] = Field(min_length=1, max_length=200)
    confirm: str


def _clean_values(t: Table, values: dict[str, Any], *, creating: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, v in values.items():
        if name not in t.c:
            raise ApiError(422, "validation_error", f"Unknown column '{name[:40]}'.")
        c = t.c[name]
        if is_hidden_column(name):
            raise ApiError(403, "table_protected", f"Column '{name}' cannot be edited here.")
        if c.computed is not None:
            raise ApiError(422, "validation_error", f"Column '{name}' is generated.")
        if c.primary_key and not creating:
            raise ApiError(422, "validation_error", "Primary key columns cannot be changed.")
        out[name] = _coerce(c, v)
    return out


def _db_error(exc: DBAPIError) -> ApiError:
    if isinstance(exc, IntegrityError):
        return ApiError(409, "constraint_violation", "The database rejected this change (duplicate value, missing "
                        "reference or referenced by other records).")
    return ApiError(400, "database_error", "The database rejected this statement.")


@router.post("/tables/{table}/rows")
def insert_row(table: str, body: InsertBody, actor: User = Depends(require_permission("mysql:write")),
               session: Session = Depends(db.get_db)) -> dict:
    t = _get_table(table)
    _writable(table, t)
    vals = _clean_values(t, body.values, creating=True)
    try:
        res = session.execute(t.insert().values(**vals))
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        audit.record("db.record_create_failed", actor=actor, result="failure", resource_type=f"table:{table}")
        raise _db_error(exc) from exc
    key = {c.name: (res.inserted_primary_key[i] if res.inserted_primary_key else None)
           for i, c in enumerate(t.primary_key.columns)}
    audit.record("db.record_created", actor=actor, resource_type=f"table:{table}", resource_id=json.dumps(key, default=str),
                 changes=audit.diff({}, vals))
    return {"ok": True, "key": key}


@router.patch("/tables/{table}/rows")
def update_row(table: str, body: UpdateBody, actor: User = Depends(require_permission("mysql:write")),
               session: Session = Depends(db.get_db)) -> dict:
    t = _get_table(table)
    _writable(table, t)
    vals = _clean_values(t, body.values, creating=False)
    where = _pk_where(t, body.key)
    before = session.execute(select(t).where(where).with_for_update()).mappings().first()
    if before is None:
        raise ApiError(404, "record_not_found", "Record not found.")
    if "updated_at" in t.c and "updated_at" not in vals:
        vals["updated_at"] = func.now()
    try:
        session.execute(t.update().where(where).values(**vals))
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        audit.record("db.record_update_failed", actor=actor, result="failure", resource_type=f"table:{table}",
                     resource_id=json.dumps(body.key, default=str))
        raise _db_error(exc) from exc
    clean_before = {k: _jsonable(before[k], full=True) for k in body.values if k in before}
    clean_after = {k: _jsonable(v, full=True) for k, v in body.values.items()}
    audit.record("db.record_modified", actor=actor, resource_type=f"table:{table}",
                 resource_id=json.dumps(body.key, default=str), changes=audit.diff(clean_before, clean_after))
    return {"ok": True, "changed": sorted(body.values)}


@router.delete("/tables/{table}/rows")
def delete_row(table: str, body: KeyBody, actor: User = Depends(require_permission("mysql:write")),
               session: Session = Depends(db.get_db)) -> dict:
    t = _get_table(table)
    _writable(table, t)
    try:
        n = session.execute(t.delete().where(_pk_where(t, body.key))).rowcount
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        audit.record("db.record_delete_failed", actor=actor, result="failure", resource_type=f"table:{table}",
                     resource_id=json.dumps(body.key, default=str))
        raise _db_error(exc) from exc
    if not n:
        raise ApiError(404, "record_not_found", "Record not found.")
    audit.record("db.record_deleted", actor=actor, resource_type=f"table:{table}",
                 resource_id=json.dumps(body.key, default=str), severity="notice")
    return {"ok": True}


@router.post("/tables/{table}/rows/bulk-delete")
def bulk_delete(table: str, body: BulkDeleteBody, actor: User = Depends(require_permission("mysql:write")),
                session: Session = Depends(db.get_db)) -> dict:
    t = _get_table(table)
    _writable(table, t)
    expected = f"DELETE {len(body.keys)} ROWS"
    if body.confirm != expected:
        raise ApiError(400, "confirmation_mismatch", f"Type '{expected}' to confirm.")
    try:
        deleted = 0
        for k in body.keys:  # one transaction: all or nothing
            deleted += session.execute(t.delete().where(_pk_where(t, k))).rowcount or 0
        session.commit()
    except DBAPIError as exc:
        session.rollback()
        audit.record("db.bulk_delete_failed", actor=actor, result="failure", resource_type=f"table:{table}")
        raise _db_error(exc) from exc
    audit.record("db.bulk_deleted", actor=actor, resource_type=f"table:{table}", severity="warning",
                 context={"requested": len(body.keys), "deleted": deleted})
    return {"ok": True, "deleted": deleted}


# -------------------------------------------------------------------------- export
@router.get("/tables/{table}/export")
def export(table: str, format: Literal["csv", "json"] = "csv",
           actor: User = Depends(require_permission("mysql:export")), session: Session = Depends(db.get_db),
           search: str | None = Query(None, max_length=120), sort: str | None = Query(None, max_length=64),
           order: Literal["asc", "desc"] = "desc", columns: str | None = Query(None, max_length=1000),
           f: list[str] = Query(default=[])) -> Response:
    t = _get_table(table)
    sel, where, order_cols = _build_query(t, search, f, sort, order, columns)
    res = session.execute(select(*sel).where(where).order_by(*order_cols).limit(MAX_EXPORT_ROWS)).mappings().all()
    data = [{k: _jsonable(v, full=True) for k, v in r.items()} for r in res]
    audit.record("db.exported", actor=actor, resource_type=f"table:{table}", severity="notice",
                 context={"format": format, "rows": len(data), "truncated": len(data) >= MAX_EXPORT_ROWS})
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    if format == "json":
        body, mime = json.dumps(data, indent=2, ensure_ascii=False), "application/json"
    else:
        buf = io.StringIO()
        w = csv.writer(buf)
        names = [c.name for c in sel]
        w.writerow(names)
        for r in data:
            w.writerow([csv_safe(json.dumps(r[n], ensure_ascii=False) if isinstance(r[n], (dict, list)) else r[n]) for n in names])
        body, mime = buf.getvalue(), "text/csv"
    return Response(body, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{table}-{stamp}.{format}"'})
