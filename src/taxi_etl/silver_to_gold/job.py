"""Thin orchestration entrypoint for the Silver-to-Gold Star Schema v2 Glue job."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from taxi_etl.common.config import SilverToGoldConfig, parse_silver_to_gold_args
from taxi_etl.common.contracts import GoldContract, load_gold_contract
from taxi_etl.common.iceberg_sql import qualify_table_name
from taxi_etl.common.spark import create_spark_session
from taxi_etl.silver_to_gold.dimensions import (
    DEFAULT_SEEDS_DIR,
    STATIC_SEED_TABLES,
    build_dim_date_df,
    build_dim_time_df,
    load_static_seed_df,
)
from taxi_etl.silver_to_gold.fact import (
    build_fact_trips_df,
    filter_silver_by_batch_months,
    parse_batch_months,
)
from taxi_etl.silver_to_gold.iceberg import (
    ensure_gold_tables,
    merge_fact_trips,
    merge_gold_dimension,
)
from taxi_etl.silver_to_gold.location import build_dim_location_df
from taxi_etl.silver_to_gold.reconciliation import (
    format_reconciliation_failure,
    run_gold_reconciliation,
)

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

logger = logging.getLogger(__name__)


def _resolve_seed_uri(seeds_path: str | None, dim_name: str) -> str:
    base = seeds_path.rstrip("/") if seeds_path else str(DEFAULT_SEEDS_DIR)
    if base.startswith("s3://"):
        return f"{base}/{dim_name}.csv"
    return str(Path(base) / f"{dim_name}.csv")


def _collect_int_keys(
    spark: SparkSession,
    full_table_name: str,
    pk_col: str,
) -> tuple[int, ...]:
    rows = spark.table(full_table_name).select(pk_col).distinct().collect()
    return tuple(int(r[pk_col]) for r in rows if r[pk_col] is not None)


def seed_static_and_calendar_dimensions(
    spark: SparkSession,
    dim_tables: dict[str, str],
    *,
    seeds_path: str | None = None,
    contract: GoldContract | None = None,
) -> None:
    """Idempotently populate static seed dims plus dim_date and dim_time."""
    gold = contract or load_gold_contract()
    for dim_name in STATIC_SEED_TABLES:
        seed_uri = _resolve_seed_uri(seeds_path, dim_name)
        seed_df = load_static_seed_df(spark, dim_name, seed_uri, contract=gold)
        merge_gold_dimension(
            spark=spark,
            dim_df=seed_df,
            full_table_name=dim_tables[dim_name],
            dim_name=dim_name,
            contract=gold,
        )

    dim_date_df = build_dim_date_df(spark, contract=gold)
    merge_gold_dimension(
        spark=spark,
        dim_df=dim_date_df,
        full_table_name=dim_tables["dim_date"],
        dim_name="dim_date",
        contract=gold,
    )

    dim_time_df = build_dim_time_df(spark, contract=gold)
    merge_gold_dimension(
        spark=spark,
        dim_df=dim_time_df,
        full_table_name=dim_tables["dim_time"],
        dim_name="dim_time",
        contract=gold,
    )


def run_silver_to_gold(
    spark: SparkSession,
    config: SilverToGoldConfig,
    *,
    raise_on_reconciliation_failure: bool = True,
    s3_client: Any | None = None,
) -> dict[str, Any]:
    """Execute Silver-to-Gold Star Schema v2 loads and post-load reconciliation."""
    gold = load_gold_contract(contracts_dir=config.contracts_dir)
    months = parse_batch_months(config.batch_months)

    fact_table_name, dim_tables = ensure_gold_tables(
        spark=spark,
        catalog_name=config.catalog_name,
        database=config.gold_database,
        fact_table=config.fact_table,
        contract=gold,
    )

    seed_static_and_calendar_dimensions(
        spark=spark,
        dim_tables=dim_tables,
        seeds_path=config.seeds_path,
        contract=gold,
    )

    silver_full_name = qualify_table_name(
        config.catalog_name,
        config.silver_database,
        config.silver_clean_table,
    )
    silver_batch_df = filter_silver_by_batch_months(
        spark.table(silver_full_name),
        batch_months=months,
    )

    fact_df = build_fact_trips_df(
        silver_batch_df,
        valid_vendor_keys=_collect_int_keys(
            spark, dim_tables["dim_vendor"], "vendor_key"
        ),
        valid_payment_type_keys=_collect_int_keys(
            spark, dim_tables["dim_payment_type"], "payment_type_key"
        ),
        valid_rate_code_keys=_collect_int_keys(
            spark, dim_tables["dim_rate_code"], "rate_code_key"
        ),
        valid_date_keys=_collect_int_keys(spark, dim_tables["dim_date"], "date_key"),
        contract=gold,
    ).cache()

    try:
        dim_location_df = build_dim_location_df(
            spark,
            fact_df,
            include_unknown_row=True,
            contract=gold,
        )
        merge_gold_dimension(
            spark=spark,
            dim_df=dim_location_df,
            full_table_name=dim_tables["dim_location"],
            dim_name="dim_location",
            contract=gold,
        )
        merge_fact_trips(
            spark=spark,
            fact_df=fact_df,
            full_table_name=fact_table_name,
            contract=gold,
        )

        batch_rows = fact_df.count()
        reconciliation = run_gold_reconciliation(
            spark=spark,
            catalog_name=config.catalog_name,
            silver_database=config.silver_database,
            silver_clean_table=config.silver_clean_table,
            gold_database=config.gold_database,
            fact_table=config.fact_table,
            dim_tables=dim_tables,
            batch_months=list(months),
            batch_id=config.batch_id,
            job_name=config.job_name,
            job_run_id=config.resolved_job_run_id,
            report_path=config.reconciliation_report_path,
            s3_client=s3_client,
            contract=gold,
        )
        summary = {
            "batch_id": config.batch_id,
            "job_name": config.job_name,
            "job_run_id": config.resolved_job_run_id,
            "batch_months": list(months),
            "fact_table": fact_table_name,
            "fact_batch_rows": batch_rows,
            "reconciliation": reconciliation.to_dict(),
        }
        logger.info("Gold Silver-to-Gold load complete: %s", summary)
        if raise_on_reconciliation_failure and not reconciliation.passed:
            raise RuntimeError(format_reconciliation_failure(reconciliation))
        return summary
    finally:
        fact_df.unpersist()


def main(argv: Sequence[str] | None = None) -> None:
    """CLI / AWS Glue entrypoint for the Silver-to-Gold job."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    config = parse_silver_to_gold_args(argv)
    spark = create_spark_session(app_name=config.job_name)
    try:
        run_silver_to_gold(spark=spark, config=config)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
