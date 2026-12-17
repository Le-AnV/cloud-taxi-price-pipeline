"""Iceberg DDL builders and idempotent writers for taxi_silver tables."""

from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING

from taxi_etl.common.contracts import SilverContract, load_silver_contract

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession

_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_ICEBERG_SQL_TYPES: dict[str, str] = {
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


def _validate_qualified_table_name(full_table_name: str) -> str:
    parts = full_table_name.split(".")
    if len(parts) not in (2, 3):
        raise ValueError(
            f"Expected <db>.<table> or <catalog>.<db>.<table>, got: {full_table_name!r}"
        )
    for part in parts:
        validate_sql_identifier(part, label="table_name_part")
    return full_table_name


def _iceberg_sql_type(type_name: str) -> str:
    try:
        return _ICEBERG_SQL_TYPES[type_name.lower()]
    except KeyError as exc:
        raise ValueError(f"Unsupported Iceberg SQL type: {type_name!r}") from exc


def build_create_clean_table_sql(
    full_table_name: str,
    contract: SilverContract | None = None,
) -> str:
    """Build Iceberg CREATE TABLE IF NOT EXISTS DDL for taxi_silver.trips_clean."""
    table_name = _validate_qualified_table_name(full_table_name)
    silver = contract or load_silver_contract()

    col_defs = []
    for col in silver.clean_columns:
        sql_type = _iceberg_sql_type(col.data_type)
        null_clause = " NOT NULL" if not col.nullable else ""
        col_defs.append(f"  {col.name} {sql_type}{null_clause}")

    columns_sql = ",\n".join(col_defs)
    partitions_sql = ", ".join(silver.clean_partition_by)
    return (
        f"CREATE TABLE IF NOT EXISTS {table_name} (\n"
        f"{columns_sql}\n"
        f")\n"
        f"USING iceberg\n"
        f"PARTITIONED BY ({partitions_sql})\n"
        f"TBLPROPERTIES (\n"
        f"  'format-version' = '2',\n"
        f"  'write.parquet.compression-codec' = 'zstd'\n"
        f")"
    )


def build_create_rejected_table_sql(
    full_table_name: str,
    contract: SilverContract | None = None,
) -> str:
    """Build Iceberg CREATE TABLE IF NOT EXISTS DDL for taxi_silver.trips_rejected.

    Non-lineage trip columns remain nullable so rows rejected for
    MISSING_REQUIRED_FIELD can be stored safely.
    """
    table_name = _validate_qualified_table_name(full_table_name)
    silver = contract or load_silver_contract()

    col_defs = []
    for col in silver.clean_columns:
        sql_type = _iceberg_sql_type(col.data_type)
        null_clause = " NOT NULL" if (col.lineage and not col.nullable) else ""
        col_defs.append(f"  {col.name} {sql_type}{null_clause}")

    for col in silver.rejected_additional_columns:
        sql_type = _iceberg_sql_type(col.data_type)
        null_clause = " NOT NULL" if not col.nullable else ""
        col_defs.append(f"  {col.name} {sql_type}{null_clause}")

    columns_sql = ",\n".join(col_defs)
    partitions_sql = ", ".join(silver.rejected_partition_by)
    return (
        f"CREATE TABLE IF NOT EXISTS {table_name} (\n"
        f"{columns_sql}\n"
        f")\n"
        f"USING iceberg\n"
        f"PARTITIONED BY ({partitions_sql})\n"
        f"TBLPROPERTIES (\n"
        f"  'format-version' = '2',\n"
        f"  'write.parquet.compression-codec' = 'zstd'\n"
        f")"
    )


def build_merge_clean_sql(
    full_table_name: str,
    source_view: str,
    contract: SilverContract | None = None,
) -> str:
    """Build an idempotent Iceberg MERGE INTO statement for trips_clean."""
    table_name = _validate_qualified_table_name(full_table_name)
    view_name = validate_sql_identifier(source_view, label="source_view")
    silver = contract or load_silver_contract()

    join_conditions = "\n  AND ".join(
        f"target.{col} = source.{col}" for col in silver.business_dedupe_key
    )
    return (
        f"MERGE INTO {table_name} AS target\n"
        f"USING {view_name} AS source\n"
        f"ON {join_conditions}\n"
        f"WHEN NOT MATCHED THEN INSERT *"
    )


def build_delete_rejected_sql(
    full_table_name: str,
    *,
    source_file: str | None = None,
    batch_id: str | None = None,
) -> str:
    """Build a scoped Iceberg DELETE statement for idempotent quarantine writes."""
    table_name = _validate_qualified_table_name(full_table_name)
    if source_file is not None and source_file.strip():
        escaped = source_file.strip().replace("'", "''")
        return f"DELETE FROM {table_name} WHERE source_file = '{escaped}'"
    if batch_id is not None and batch_id.strip():
        escaped = batch_id.strip().replace("'", "''")
        return f"DELETE FROM {table_name} WHERE batch_id = '{escaped}'"
    raise ValueError("Either source_file or batch_id must be provided")


def ensure_silver_tables(
    spark: SparkSession,
    catalog_name: str,
    database: str,
    clean_table: str = "trips_clean",
    rejected_table: str = "trips_rejected",
    contract: SilverContract | None = None,
) -> tuple[str, str]:
    """Ensure the Silver Iceberg namespace and both tables exist."""
    cat = validate_sql_identifier(catalog_name, label="catalog_name")
    db = validate_sql_identifier(database, label="database")
    clean_full_name = qualify_table_name(cat, db, clean_table)
    rejected_full_name = qualify_table_name(cat, db, rejected_table)
    silver = contract or load_silver_contract()

    spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {cat}.{db}")
    spark.sql(build_create_clean_table_sql(clean_full_name, contract=silver))
    spark.sql(build_create_rejected_table_sql(rejected_full_name, contract=silver))
    return clean_full_name, rejected_full_name


def merge_trips_clean(
    spark: SparkSession,
    clean_df: DataFrame,
    full_table_name: str,
    contract: SilverContract | None = None,
) -> None:
    """Idempotently merge deduplicated clean trips into the Iceberg table."""
    silver = contract or load_silver_contract()
    temp_view = f"_silver_clean_stage_{uuid.uuid4().hex[:8]}"
    clean_df.createOrReplaceTempView(temp_view)
    try:
        merge_sql = build_merge_clean_sql(
            full_table_name=full_table_name,
            source_view=temp_view,
            contract=silver,
        )
        spark.sql(merge_sql)
    finally:
        spark.catalog.dropTempView(temp_view)


def write_trips_rejected(
    spark: SparkSession,
    rejected_df: DataFrame,
    full_table_name: str,
    *,
    source_file: str | None = None,
    batch_id: str | None = None,
) -> None:
    """Idempotently write quarantined rows to trips_rejected (no coalesce(1))."""
    delete_sql = build_delete_rejected_sql(
        full_table_name=full_table_name,
        source_file=source_file,
        batch_id=batch_id,
    )
    spark.sql(delete_sql)
    rejected_df.writeTo(full_table_name).append()
