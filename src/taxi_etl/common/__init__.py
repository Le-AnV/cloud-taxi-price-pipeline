"""Shared configuration, contract loaders, schemas, and Spark session factory."""

from __future__ import annotations

from taxi_etl.common.config import (
    BronzeToSilverConfig,
    SilverToGoldConfig,
    generate_batch_id,
    parse_bronze_to_silver_args,
    parse_silver_to_gold_args,
)
from taxi_etl.common.contracts import (
    DEFAULT_CONTRACTS_DIR,
    BronzeColumnSpec,
    BronzeContract,
    GoldColumnSpec,
    GoldContract,
    GoldDimensionSpec,
    GoldForeignKeySpec,
    SilverColumnSpec,
    SilverContract,
    load_bronze_contract,
    load_gold_contract,
    load_silver_contract,
    resolve_contracts_dir,
)
from taxi_etl.common.iceberg_sql import (
    ICEBERG_SQL_TYPES,
    iceberg_sql_type,
    qualify_table_name,
    validate_qualified_table_name,
    validate_sql_identifier,
)
from taxi_etl.common.schemas import (
    bronze_column_names,
    build_bronze_schema,
    build_gold_dimension_schema,
    build_gold_fact_schema,
    build_silver_clean_schema,
    build_silver_rejected_schema,
    gold_dimension_column_names,
    gold_fact_column_names,
    silver_clean_column_names,
    silver_rejected_column_names,
)
from taxi_etl.common.spark import create_spark_session

__all__ = [
    "DEFAULT_CONTRACTS_DIR",
    "ICEBERG_SQL_TYPES",
    "BronzeColumnSpec",
    "BronzeContract",
    "BronzeToSilverConfig",
    "GoldColumnSpec",
    "GoldContract",
    "GoldDimensionSpec",
    "GoldForeignKeySpec",
    "SilverColumnSpec",
    "SilverContract",
    "SilverToGoldConfig",
    "bronze_column_names",
    "build_bronze_schema",
    "build_gold_dimension_schema",
    "build_gold_fact_schema",
    "build_silver_clean_schema",
    "build_silver_rejected_schema",
    "create_spark_session",
    "generate_batch_id",
    "gold_dimension_column_names",
    "gold_fact_column_names",
    "iceberg_sql_type",
    "load_bronze_contract",
    "load_gold_contract",
    "load_silver_contract",
    "parse_bronze_to_silver_args",
    "parse_silver_to_gold_args",
    "qualify_table_name",
    "resolve_contracts_dir",
    "silver_clean_column_names",
    "silver_rejected_column_names",
    "validate_qualified_table_name",
    "validate_sql_identifier",
]
