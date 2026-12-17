"""Thin orchestration entrypoint for the Bronze-to-Silver ETL job."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from taxi_etl.bronze_to_silver.reader import read_bronze_csv
from taxi_etl.bronze_to_silver.transforms import prepare_bronze_for_silver
from taxi_etl.common.config import BronzeToSilverConfig, parse_bronze_to_silver_args
from taxi_etl.common.contracts import load_bronze_contract, load_silver_contract
from taxi_etl.common.spark import create_spark_session

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession


def run_bronze_to_silver(
    spark: SparkSession,
    config: BronzeToSilverConfig,
    ingested_at: datetime | None = None,
) -> DataFrame:
    """Read Bronze CSV with explicit schema and prepare lineage-enriched Silver DF."""
    bronze_contract = load_bronze_contract(contracts_dir=config.contracts_dir)
    silver_contract = load_silver_contract(contracts_dir=config.contracts_dir)

    raw_df = read_bronze_csv(
        spark=spark,
        input_path=config.input_path,
        contract=bronze_contract,
        validate_key=config.validate_bronze_key,
    )
    return prepare_bronze_for_silver(
        df=raw_df,
        batch_id=config.batch_id,
        source_file=config.input_path,
        ingested_at=ingested_at,
        bronze_contract=bronze_contract,
        silver_contract=silver_contract,
    )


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
