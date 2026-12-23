"""Iceberg DDL builders and idempotent MERGE writers for taxi_gold tables."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from taxi_etl.common.contracts import GoldContract, load_gold_contract
from taxi_etl.common.iceberg_sql import (
    iceberg_sql_type,
    qualify_table_name,
    validate_qualified_table_name,
    validate_sql_identifier,
)

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession


def build_create_dimension_table_sql(
    full_table_name: str,
    dim_name: str,
    contract: GoldContract | None = None,
) -> str:
    """Build Iceberg CREATE TABLE IF NOT EXISTS DDL for a Gold dimension table."""
    table_name = validate_qualified_table_name(full_table_name)
    gold = contract or load_gold_contract()
    if dim_name not in gold.dimensions:
        raise ValueError(f"Unknown Gold dimension: {dim_name!r}")
    dim = gold.dimensions[dim_name]

    col_defs = []
    for col in dim.columns:
        sql_type = iceberg_sql_type(col.data_type)
        null_clause = " NOT NULL" if not col.nullable else ""
        col_defs.append(f"  {col.name} {sql_type}{null_clause}")

    columns_sql = ",\n".join(col_defs)
    return (
        f"CREATE TABLE IF NOT EXISTS {table_name} (\n"
        f"{columns_sql}\n"
        f")\n"
        f"USING iceberg\n"
        f"TBLPROPERTIES (\n"
        f"  'format-version' = '2',\n"
        f"  'write.parquet.compression-codec' = 'zstd'\n"
        f")"
    )


def build_merge_dimension_sql(
    full_table_name: str,
    source_view: str,
    primary_key: str,
) -> str:
    """Build an idempotent Iceberg MERGE INTO statement for a dimension table."""
    table_name = validate_qualified_table_name(full_table_name)
    view_name = validate_sql_identifier(source_view, label="source_view")
    pk = validate_sql_identifier(primary_key, label="primary_key")
    return (
        f"MERGE INTO {table_name} AS target\n"
        f"USING {view_name} AS source\n"
        f"ON target.{pk} = source.{pk}\n"
        f"WHEN MATCHED THEN UPDATE SET *\n"
        f"WHEN NOT MATCHED THEN INSERT *"
    )


def ensure_gold_dimension_tables(
    spark: SparkSession,
    catalog_name: str,
    database: str,
    dim_names: tuple[str, ...] | None = None,
    contract: GoldContract | None = None,
) -> dict[str, str]:
    """Ensure the Gold Iceberg namespace and dimension tables exist."""
    cat = validate_sql_identifier(catalog_name, label="catalog_name")
    db = validate_sql_identifier(database, label="database")
    gold = contract or load_gold_contract()
    targets = dim_names if dim_names is not None else tuple(gold.dimensions.keys())

    spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {cat}.{db}")
    qualified: dict[str, str] = {}
    for dim_name in targets:
        full_name = qualify_table_name(cat, db, dim_name)
        spark.sql(build_create_dimension_table_sql(full_name, dim_name, contract=gold))
        qualified[dim_name] = full_name
    return qualified


def merge_gold_dimension(
    spark: SparkSession,
    dim_df: DataFrame,
    full_table_name: str,
    dim_name: str,
    contract: GoldContract | None = None,
) -> None:
    """Idempotently upsert rows into a Gold Iceberg dimension table."""
    gold = contract or load_gold_contract()
    dim = gold.dimensions[dim_name]
    temp_view = f"_gold_{dim_name}_stage_{uuid.uuid4().hex[:8]}"
    dim_df.createOrReplaceTempView(temp_view)
    try:
        sql = build_merge_dimension_sql(
            full_table_name=full_table_name,
            source_view=temp_view,
            primary_key=dim.primary_key,
        )
        spark.sql(sql)
    finally:
        spark.catalog.dropTempView(temp_view)


def build_create_fact_table_sql(
    full_table_name: str,
    contract: GoldContract | None = None,
) -> str:
    """Build Iceberg CREATE TABLE IF NOT EXISTS DDL for taxi_gold.fact_trips."""
    table_name = validate_qualified_table_name(full_table_name)
    gold = contract or load_gold_contract()

    col_defs = []
    for col in gold.fact_columns:
        sql_type = iceberg_sql_type(col.data_type)
        null_clause = " NOT NULL" if not col.nullable else ""
        col_defs.append(f"  {col.name} {sql_type}{null_clause}")

    columns_sql = ",\n".join(col_defs)
    partitions_sql = ", ".join(gold.fact_partition_by)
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


def build_merge_fact_sql(
    full_table_name: str,
    source_view: str,
    contract: GoldContract | None = None,
) -> str:
    """Build an idempotent Iceberg MERGE INTO statement for fact_trips."""
    table_name = validate_qualified_table_name(full_table_name)
    view_name = validate_sql_identifier(source_view, label="source_view")
    gold = contract or load_gold_contract()

    join_conditions = "\n  AND ".join(
        f"target.{col} = source.{col}" for col in gold.fact_primary_key
    )
    return (
        f"MERGE INTO {table_name} AS target\n"
        f"USING {view_name} AS source\n"
        f"ON {join_conditions}\n"
        f"WHEN NOT MATCHED THEN INSERT *"
    )


def ensure_gold_tables(
    spark: SparkSession,
    catalog_name: str,
    database: str,
    fact_table: str = "fact_trips",
    contract: GoldContract | None = None,
) -> tuple[str, dict[str, str]]:
    """Ensure the Gold namespace, all 6 dimensions, and fact_trips exist."""
    gold = contract or load_gold_contract()
    dim_tables = ensure_gold_dimension_tables(
        spark=spark,
        catalog_name=catalog_name,
        database=database,
        contract=gold,
    )
    fact_full_name = qualify_table_name(catalog_name, database, fact_table)
    spark.sql(build_create_fact_table_sql(fact_full_name, contract=gold))
    return fact_full_name, dim_tables


def merge_fact_trips(
    spark: SparkSession,
    fact_df: DataFrame,
    full_table_name: str,
    contract: GoldContract | None = None,
) -> None:
    """Idempotently merge deduplicated fact trips into taxi_gold.fact_trips."""
    gold = contract or load_gold_contract()
    temp_view = f"_gold_fact_trips_stage_{uuid.uuid4().hex[:8]}"
    fact_df.createOrReplaceTempView(temp_view)
    try:
        merge_sql = build_merge_fact_sql(
            full_table_name=full_table_name,
            source_view=temp_view,
            contract=gold,
        )
        spark.sql(merge_sql)
    finally:
        spark.catalog.dropTempView(temp_view)
