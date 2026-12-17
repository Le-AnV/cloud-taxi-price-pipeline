"""Thin orchestration entrypoint for the Bronze-to-Silver Iceberg ETL job."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from taxi_etl.bronze_to_silver.iceberg import (
    ensure_silver_tables,
    merge_trips_clean,
    write_trips_rejected,
)
from taxi_etl.bronze_to_silver.reader import read_bronze_csv
from taxi_etl.bronze_to_silver.transforms import prepare_bronze_for_silver
from taxi_etl.bronze_to_silver.validation import (
    BatchDQMetrics,
    compute_dq_metrics,
    split_clean_and_rejected,
)
from taxi_etl.common.config import BronzeToSilverConfig, parse_bronze_to_silver_args
from taxi_etl.common.contracts import load_bronze_contract, load_silver_contract
from taxi_etl.common.spark import create_spark_session

if TYPE_CHECKING:
    from pyspark.sql import SparkSession


def run_bronze_to_silver(
    spark: SparkSession,
    config: BronzeToSilverConfig,
    ingested_at: datetime | None = None,
    *,
    write_tables: bool = True,
) -> BatchDQMetrics:
    """Execute Bronze-to-Silver validation, deduplication, and Iceberg writes."""
    bronze_contract = load_bronze_contract(contracts_dir=config.contracts_dir)
    silver_contract = load_silver_contract(contracts_dir=config.contracts_dir)

    raw_df = read_bronze_csv(
        spark=spark,
        input_path=config.input_path,
        contract=bronze_contract,
        validate_key=config.validate_bronze_key,
    )
    prepared_df = prepare_bronze_for_silver(
        df=raw_df,
        batch_id=config.batch_id,
        source_file=config.input_path,
        ingested_at=ingested_at,
        bronze_contract=bronze_contract,
        silver_contract=silver_contract,
    )
    split = split_clean_and_rejected(prepared_df, contract=silver_contract)

    clean_df = split.clean_df.cache()
    rejected_df = split.rejected_df.cache()
    try:
        rows_clean = clean_df.count()
        reason_rows = rejected_df.groupBy("reject_reason").count().collect()
        reject_reason_counts = {
            str(row["reject_reason"]): int(row["count"]) for row in reason_rows
        }

        metrics = compute_dq_metrics(
            batch_id=config.batch_id,
            source_file=config.input_path,
            rows_clean=rows_clean,
            reject_reason_counts=reject_reason_counts,
            contract=silver_contract,
        )

        if write_tables:
            clean_full_name, rejected_full_name = ensure_silver_tables(
                spark=spark,
                catalog_name=config.catalog_name,
                database=config.silver_database,
                clean_table=config.clean_table,
                rejected_table=config.rejected_table,
                contract=silver_contract,
            )
            merge_trips_clean(
                spark=spark,
                clean_df=clean_df,
                full_table_name=clean_full_name,
                contract=silver_contract,
            )
            write_trips_rejected(
                spark=spark,
                rejected_df=rejected_df,
                full_table_name=rejected_full_name,
                source_file=config.input_path,
                batch_id=config.batch_id,
            )

        return metrics
    finally:
        clean_df.unpersist()
        rejected_df.unpersist()


def main(argv: Sequence[str] | None = None) -> None:
    """CLI / AWS Glue entrypoint for the Bronze-to-Silver job."""
    config = parse_bronze_to_silver_args(argv)
    spark = create_spark_session(app_name="bronze_to_silver")
    try:
        run_bronze_to_silver(spark=spark, config=config)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
