"""Pure DataFrame transform functions for Bronze-to-Silver standardization."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from taxi_etl.common.contracts import (
    BronzeContract,
    SilverContract,
    load_bronze_contract,
    load_silver_contract,
)
from taxi_etl.common.schemas import silver_clean_column_names

if TYPE_CHECKING:
    from pyspark.sql import DataFrame


def normalize_bronze_header_aliases(
    df: DataFrame,
    contract: BronzeContract | None = None,
) -> DataFrame:
    """Rename known Bronze header aliases (e.g. RatecodeID) to canonical names."""
    bronze = contract or load_bronze_contract()
    alias_map = bronze.alias_to_canonical()
    existing = set(df.columns)
    result = df
    for alias, canonical in alias_map.items():
        if alias in existing and canonical not in existing:
            result = result.withColumnRenamed(alias, canonical)
            existing.remove(alias)
            existing.add(canonical)
    return result


def validate_bronze_columns(
    columns: Sequence[str],
    contract: BronzeContract | None = None,
) -> None:
    """Ensure all canonical Bronze contract columns are present."""
    bronze = contract or load_bronze_contract()
    present = set(columns)
    missing = [col.name for col in bronze.columns if col.name not in present]
    if missing:
        raise ValueError(
            f"Bronze DataFrame is missing required contract columns: {missing}"
        )


def standardize_bronze_columns(
    df: DataFrame,
    bronze_contract: BronzeContract | None = None,
    silver_contract: SilverContract | None = None,
) -> DataFrame:
    """Rename and explicitly cast the 19 Bronze columns to Silver types.

    Does not drop nulls or duplicates; validity checks and quarantine routing
    are handled in a dedicated downstream stage.
    """
    bronze = bronze_contract or load_bronze_contract()
    silver = silver_contract or load_silver_contract()

    normalized_df = normalize_bronze_header_aliases(df, contract=bronze)
    validate_bronze_columns(normalized_df.columns, contract=bronze)

    import pyspark.sql.functions as F

    silver_types = silver.column_types()
    projections = []
    for col_spec in bronze.columns:
        target_name = col_spec.silver_column
        target_type = silver_types[target_name]
        projections.append(F.col(col_spec.name).cast(target_type).alias(target_name))
    return normalized_df.select(*projections)


def add_lineage_columns(
    df: DataFrame,
    batch_id: str,
    source_file: str | None = None,
    ingested_at: datetime | None = None,
) -> DataFrame:
    """Attach batch_id, source_file, and ingested_at lineage columns."""
    if not isinstance(batch_id, str) or not batch_id.strip():
        raise ValueError("batch_id must be a non-empty string")

    import pyspark.sql.functions as F

    clean_batch_id = batch_id.strip()
    source_expr = (
        F.lit(source_file.strip()).cast("string")
        if source_file is not None and source_file.strip()
        else F.input_file_name().cast("string")
    )

    if ingested_at is not None:
        utc_ts = (
            ingested_at.astimezone(UTC)
            if ingested_at.tzinfo is not None
            else ingested_at.replace(tzinfo=UTC)
        )
        ingested_expr = F.lit(utc_ts).cast("timestamp")
    else:
        ingested_expr = F.current_timestamp()

    return (
        df.withColumn("batch_id", F.lit(clean_batch_id).cast("string"))
        .withColumn("source_file", source_expr)
        .withColumn("ingested_at", ingested_expr)
    )


def prepare_bronze_for_silver(
    df: DataFrame,
    batch_id: str,
    source_file: str | None = None,
    ingested_at: datetime | None = None,
    bronze_contract: BronzeContract | None = None,
    silver_contract: SilverContract | None = None,
) -> DataFrame:
    """Standardize Bronze columns, attach lineage, and project Silver column order."""
    bronze = bronze_contract or load_bronze_contract()
    silver = silver_contract or load_silver_contract()

    standardized = standardize_bronze_columns(
        df,
        bronze_contract=bronze,
        silver_contract=silver,
    )
    with_lineage = add_lineage_columns(
        standardized,
        batch_id=batch_id,
        source_file=source_file,
        ingested_at=ingested_at,
    )
    return with_lineage.select(*silver_clean_column_names(silver))
