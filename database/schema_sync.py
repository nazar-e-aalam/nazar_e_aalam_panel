from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.schema import CreateColumn, CreateIndex, CreateTable

logger = logging.getLogger("database.schema_sync")


@dataclass
class SyncReport:
    applied: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return not self.errors


def sync_schema(
    engine: Engine,
    metadata,
    *,
    dry_run: bool = True,
) -> SyncReport:

    report = SyncReport()

    if engine.dialect.name not in {"mysql", "mariadb"}:
        raise RuntimeError(
            "Only MySQL and MariaDB are supported."
        )

    dialect = engine.dialect
    quote = dialect.identifier_preparer.quote

    def execute(connection, sql: str):
        report.planned.append(sql)

        if dry_run:
            logger.info("[DRY RUN] %s", sql)
            return

        try:
            connection.execute(text(sql))
            report.applied.append(sql)
            logger.info("[APPLIED] %s", sql)

        except Exception as exc:
            report.errors.append(f"{sql}: {exc}")
            logger.exception("Schema operation failed")
            raise

    with engine.connect() as connection:
        inspector = inspect(connection)

        existing_tables = set(
            inspector.get_table_names()
        )

        model_tables = {
            table.name
            for table in metadata.sorted_tables
        }

        for table in metadata.sorted_tables:
            table_name = table.name
            quoted_table = quote(table_name)

            # 1. Create missing tables.
            if table_name not in existing_tables:
                sql = str(
                    CreateTable(table).compile(
                        dialect=dialect
                    )
                )

                execute(connection, sql)

                for index in table.indexes:
                    execute(
                        connection,
                        str(
                            CreateIndex(index).compile(
                                dialect=dialect
                            )
                        ),
                    )

                continue

            # 2. Inspect existing columns.
            existing_columns = {
                column["name"]: column
                for column in inspector.get_columns(
                    table_name
                )
            }

            available_columns = set(existing_columns)

            for column in table.columns:

                if column.name in existing_columns:
                    actual = existing_columns[column.name]

                    expected_type = str(
                        column.type.compile(dialect=dialect)
                    ).lower()

                    actual_type = str(
                        actual["type"].compile(dialect=dialect)
                    ).lower()

                    if expected_type != actual_type:
                        report.warnings.append(
                            f"{table_name}.{column.name}: "
                            f"type difference: "
                            f"{actual_type} -> {expected_type}"
                        )

                    if actual["nullable"] != column.nullable:
                        report.warnings.append(
                            f"{table_name}.{column.name}: "
                            "nullable constraint differs"
                        )

                    continue

                # Block potentially unsafe additions.
                if (
                    column.primary_key
                    or column.foreign_keys
                    or column.unique
                    or column.computed is not None
                    or column.identity is not None
                ):
                    report.warnings.append(
                        f"{table_name}.{column.name}: "
                        "requires manual migration"
                    )
                    continue

                if (
                    not column.nullable
                    and column.server_default is None
                ):
                    report.warnings.append(
                        f"{table_name}.{column.name}: "
                        "required column without server default"
                    )
                    continue

                definition = str(
                    CreateColumn(column).compile(
                        dialect=dialect
                    )
                )

                execute(
                    connection,
                    f"ALTER TABLE {quoted_table} "
                    f"ADD COLUMN {definition}",
                )

                available_columns.add(column.name)

            # 3. Report obsolete columns.
            expected_columns = {
                column.name
                for column in table.columns
            }

            for name in existing_columns.keys() - expected_columns:
                report.warnings.append(
                    f"{table_name}.{name}: "
                    "extra database column preserved"
                )

            # 4. Create missing non-unique indexes.
            existing_indexes = {
                index["name"]
                for index in inspector.get_indexes(
                    table_name
                )
            }

            for index in table.indexes:
                if index.name in existing_indexes:
                    continue

                if index.unique:
                    report.warnings.append(
                        f"{table_name}.{index.name}: "
                        "unique index requires manual review"
                    )
                    continue

                if not all(
                    column.name in available_columns
                    for column in index.columns
                ):
                    report.warnings.append(
                        f"{table_name}.{index.name}: "
                        "index references missing columns"
                    )
                    continue

                execute(
                    connection,
                    str(
                        CreateIndex(index).compile(
                            dialect=dialect
                        )
                    ),
                )

        # 5. Preserve tables not present in models.
        for table_name in existing_tables - model_tables:
            report.warnings.append(
                f"{table_name}: extra table preserved"
            )

        if not dry_run:
            connection.commit()

    return report