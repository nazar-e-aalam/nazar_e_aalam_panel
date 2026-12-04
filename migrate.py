"""Additive MariaDB/MySQL schema synchronization. No data DML; includes a narrowly scoped NULL-only device_id type repair. Run with application writers stopped."""
from __future__ import annotations

import argparse
import hashlib
import logging
import re
from sqlalchemy import Column, inspect, text
from sqlalchemy.schema import CreateColumn, CreateIndex, AddConstraint, UniqueConstraint
from database.database import Base, db
from database import models, support  # noqa: F401

log = logging.getLogger('migration')


def normalized_type(value, dialect):
    sql = str(value.compile(dialect=dialect)).upper().strip()
    sql = re.sub(r"\b(BIGINT|INTEGER|INT|SMALLINT|MEDIUMINT)\(\d+\)", r"\1", sql)
    sql = re.sub(r"\bINT\b", "INTEGER", sql)
    if sql in {"BOOL", "BOOLEAN", "TINYINT(1)"}:
        return "BOOLEAN"
    return sql


def migrate(dry_run=False):
    metadata = Base.metadata
    if not metadata.tables:
        raise RuntimeError('No models registered')
    counts = dict(applied=0, planned=0, warnings=0, errors=0)
    def warn(message):
        counts['warnings'] += 1
        log.warning(message)
    with db.engine.connect() as conn:
        dialect = conn.dialect
        if dialect.name not in ('mysql', 'mariadb'):
            raise RuntimeError('MariaDB/MySQL required')
        q = dialect.identifier_preparer.quote
        database = conn.exec_driver_sql('SELECT DATABASE()').scalar_one()
        if not database:
            raise RuntimeError('No database selected')
        lock = 'schema_sync_' + hashlib.sha256(database.encode()).hexdigest()[:40]
        if conn.execute(text('SELECT GET_LOCK(:n, 30)'), {'n': lock}).scalar() != 1:
            raise RuntimeError('Migration lock unavailable')
        def run(sql):
            counts['planned'] += 1
            log.info('%s %s', 'PREVIEW' if dry_run else 'APPLY', sql)
            if not dry_run:
                try:
                    conn.exec_driver_sql(sql)
                    conn.commit()
                    counts['applied'] += 1
                except Exception:
                    counts['errors'] += 1
                    conn.rollback()
                    log.exception('DDL failed')
                    return False
            return True
        def full(t):
            return (q(t.schema) + '.' if t.schema else '') + q(t.name)
        def exists(t):
            return inspect(conn).has_table(t.name, schema=t.schema)
        def columns(t):
            return {c['name']: c for c in inspect(conn).get_columns(t.name, schema=t.schema)}
        pending_repairs = set()
        try:
            log.info('Database: %s | Models: %d', database, len(metadata.tables))
            tables = list(metadata.sorted_tables)
            missing = [t for t in tables if not exists(t)]
            # Add columns to existing tables before creating dependent tables.
            for t in tables:
                if not exists(t):
                    continue
                actual = columns(t)
                has_rows = conn.exec_driver_sql(f'SELECT 1 FROM {full(t)} LIMIT 1').first() is not None
                for c in t.columns:
                    if c.name in actual:
                        a = actual[c.name]
                        if a['nullable'] != c.nullable:
                            warn(f'{t.name}.{c.name}: nullability differs; preserved')
                        old = normalized_type(a['type'], dialect)
                        new_type = normalized_type(c.type, dialect)
                        alias = getattr(dialect, "is_mariadb", False) and old == 'LONGTEXT' and new_type == 'JSON'
                        if old != new_type and not alias:
                            # Narrow, intentional repair: earlier migration used VARCHAR
                            # for a nullable numeric foreign key. Never convert values.
                            eligible = (
                                t.name == 'refresh_tokens' and c.name == 'device_id'
                                and old == 'VARCHAR(36)' and new_type == 'BIGINT'
                                and a['nullable'] and c.nullable
                                and a.get('default') is None and c.server_default is None
                                and not a.get('comment') and not c.comment
                                and not any(c.name in f['constrained_columns'] for f in
                                            inspect(conn).get_foreign_keys(t.name, schema=t.schema))
                            )
                            if eligible:
                                target = metadata.tables.get('device_profiles')
                                eligible = (target is not None and exists(target)
                                            and 'id' in columns(target)
                                            and normalized_type(columns(target)['id']['type'], dialect) == 'BIGINT')
                            if eligible and conn.exec_driver_sql(
                                f'SELECT 1 FROM {full(t)} WHERE {q(c.name)} IS NOT NULL LIMIT 1'
                            ).first() is None:
                                log.info('Safe repair: %s.%s (all values NULL)', t.name, c.name)
                                if run(f'ALTER TABLE {full(t)} MODIFY COLUMN {q(c.name)} BIGINT NULL'):
                                    if dry_run:
                                        pending_repairs.add((t.name, c.name))
                            else:
                                warn(f'{t.name}.{c.name}: type differs ({old} vs {new_type}); preserved')
                        continue
                    if c.primary_key or c.identity is not None or c.computed is not None or c.system:
                        warn(f'{t.name}.{c.name}: unsupported special column')
                        continue
                    nullable = c.nullable
                    if has_rows and not nullable and c.server_default is None:
                        nullable = True
                        warn(f'{t.name}.{c.name}: nullable compatibility fallback; legacy values remain NULL')
                    new = Column(c.name, c.type, nullable=nullable,
                                 server_default=c.server_default.arg if c.server_default is not None else None,
                                 comment=c.comment)
                    run(f'ALTER TABLE {full(t)} ADD COLUMN {CreateColumn(new).compile(dialect=dialect)}')
            # SQLAlchemy handles dependency order and new-table constraints.
            if missing:
                for t in missing:
                    log.info('Missing table: %s', t.fullname)
                if not dry_run:
                    metadata.create_all(conn, tables=missing, checkfirst=True)
                    conn.commit()
                    counts['applied'] += len(missing)
                counts['planned'] += len(missing)
            for t in tables:
                if not exists(t):
                    continue
                actual = columns(t)
                ins = inspect(conn)
                indexes = ins.get_indexes(t.name, schema=t.schema)
                uniques = ins.get_unique_constraints(t.name, schema=t.schema)
                names = {i['name'] for i in indexes + uniques}
                unique_sets = {tuple(i['column_names']) for i in uniques + [i for i in indexes if i.get('unique')]}
                for constraint in t.constraints:
                    if not isinstance(constraint, UniqueConstraint):
                        continue
                    cols = tuple(c.name for c in constraint.columns)
                    if cols in unique_sets:
                        continue
                    if not set(cols) <= actual.keys():
                        warn(f'{t.name}: unique constraint deferred; missing columns')
                        continue
                    if constraint.name and constraint.name in names:
                        warn(f'{t.name}: conflicting constraint name {constraint.name}')
                        continue
                    if run(str(AddConstraint(constraint).compile(dialect=dialect))):
                        unique_sets.add(cols)
                        if constraint.name:
                            names.add(constraint.name)
                for idx in sorted(t.indexes, key=lambda i: i.name or ''):
                    cols = tuple(c.name for c in idx.columns)
                    if idx.name in names:
                        continue
                    if idx.unique and cols in unique_sets:
                        continue
                    if not set(cols) <= actual.keys():
                        warn(f'{t.name}.{idx.name}: index deferred; missing columns')
                        continue
                    if run(str(CreateIndex(idx).compile(dialect=dialect))):
                        names.add(idx.name)
                existing_fks = inspect(conn).get_foreign_keys(t.name, schema=t.schema)
                for fk in t.foreign_key_constraints:
                    local = tuple(c.name for c in fk.columns)
                    remote = fk.referred_table
                    remote_cols = tuple(e.column.name for e in fk.elements)
                    matches = [f for f in existing_fks if tuple(f['constrained_columns']) == local]
                    if matches:
                        if not any(f['referred_table'] == remote.name and tuple(f['referred_columns']) == remote_cols for f in matches):
                            warn(f'{t.name}.{local}: existing foreign key differs; preserved')
                        continue
                    if not set(local) <= actual.keys() or not exists(remote) or not set(remote_cols) <= columns(remote).keys():
                        warn(f'{t.name}.{local}: foreign key deferred; missing columns/table')
                        continue
                    # Do not attempt a known incompatible foreign key.
                    remote_actual = columns(remote)
                    incompatible = False
                    for l, r in zip(local, remote_cols):
                        lt = normalized_type(actual[l]['type'], dialect)
                        rt = normalized_type(remote_actual[r]['type'], dialect)
                        if (t.name, l) in pending_repairs:
                            lt = 'BIGINT'
                        if lt != rt:
                            incompatible = True
                            warn(f'{t.name}.{l}: FK type mismatch ({lt} vs {rt})')
                    if incompatible:
                        counts['errors'] += 1
                        continue
                    # MariaDB validates existing rows and types. Never disable FK checks.
                    run(str(AddConstraint(fk).compile(dialect=dialect)))
            if not dry_run:
                for t in tables:
                    if not exists(t):
                        counts['errors'] += 1
                        log.error('Missing table: %s', t.name)
                        continue
                    for name in set(t.columns.keys()) - columns(t).keys():
                        counts['errors'] += 1
                        log.error('Missing column: %s.%s', t.name, name)
        finally:
            conn.execute(text('SELECT RELEASE_LOCK(:n)'), {'n': lock})
            conn.commit()
    log.info('Migration report: %s', counts)
    return counts['errors'] == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
    try:
        return 0 if migrate(args.dry_run) else 1
    except Exception:
        log.exception('Migration failed')
        return 1
    finally:
        db.engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
