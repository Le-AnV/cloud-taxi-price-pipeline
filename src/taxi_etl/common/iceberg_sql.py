"""Shared Iceberg SQL identifier validation and type-mapping helpers."""

from __future__ import annotations

import re

_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

ICEBERG_SQL_TYPES: dict[str, str] = {
    "string": "STRING",
    "int": "INT",
    "bigint": "BIGINT",
    "double": "DOUBLE",
    "timestamp": "TIMESTAMP",
    "date": "DATE",
    "boolean": "BOOLEAN",
}


def validate_sql_identifier(identifier: str, label: str = "identifier") -> str:
    """Validate a single SQL identifier (catalog, database, table, or view name)."""
    if not isinstance(identifier, str) or not _SQL_IDENTIFIER_RE.match(identifier):
        raise ValueError(f"Invalid SQL {label}: {identifier!r}")
    return identifier


def qualify_table_name(catalog_name: str, database: str, table: str) -> str:
    """Return a validated three-part Iceberg table name (<catalog>.<db>.<table>)."""
    cat = validate_sql_identifier(catalog_name, label="catalog_name")
    db = validate_sql_identifier(database, label="database")
    tbl = validate_sql_identifier(table, label="table")
    return f"{cat}.{db}.{tbl}"


def validate_qualified_table_name(full_table_name: str) -> str:
    """Validate a 2- or 3-part SQL table name (<db>.<table> or <cat>.<db>.<table>)."""
    parts = full_table_name.split(".")
    if len(parts) not in (2, 3):
        raise ValueError(
            f"Expected <db>.<table> or <catalog>.<db>.<table>, got: {full_table_name!r}"
        )
    for part in parts:
        validate_sql_identifier(part, label="table_name_part")
    return full_table_name


def iceberg_sql_type(type_name: str) -> str:
    """Map a contract data type string to its Iceberg Spark SQL DDL type."""
    try:
        return ICEBERG_SQL_TYPES[type_name.lower()]
    except KeyError as exc:
        raise ValueError(f"Unsupported Iceberg SQL type: {type_name!r}") from exc
