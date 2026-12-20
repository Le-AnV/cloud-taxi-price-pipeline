"""Local PySpark & Iceberg tests for Phase 3 Gold Star Schema v2 ETL."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from taxi_etl.bronze_to_silver.iceberg import ensure_silver_tables
from taxi_etl.common.config import SilverToGoldConfig
from taxi_etl.common.contracts import load_gold_contract, load_silver_contract
from taxi_etl.common.schemas import (
    build_gold_dimension_schema,
    build_gold_fact_schema,
    build_silver_clean_schema,
)
from taxi_etl.silver_to_gold.dimensions import (
    DEFAULT_SEEDS_DIR,
    STATIC_SEED_TABLES,
    build_dim_date_df,
    build_dim_time_df,
)
from taxi_etl.silver_to_gold.fact import (
    build_fact_trips_df,
    compute_trip_id_python,
)
from taxi_etl.silver_to_gold.iceberg import (
    ensure_gold_tables,
    merge_gold_dimension,
)
from taxi_etl.silver_to_gold.job import (
    run_silver_to_gold,
    seed_static_and_calendar_dimensions,
)
from taxi_etl.silver_to_gold.location import (
    build_dim_location_df,
    compute_location_key,
    location_key_expr,
)

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

pytestmark = pytest.mark.spark


def _silver_sample_rows() -> list[tuple]:
    ingested = datetime(2026, 12, 20, 6, 0, 0, tzinfo=UTC)
    return [
        # Row 1: 2016-02 valid standard trip (Empire State -> Grand Central)
        (
            2,
            datetime(2016, 2, 15, 8, 30, 0, tzinfo=UTC),
            datetime(2016, 2, 15, 8, 45, 0, tzinfo=UTC),
            1,
            2.5,
            1,
            "N",
            -73.9857,
            40.7484,
            -73.9772,
            40.7527,
            1,
            12.5,
            0.5,
            0.5,
            2.0,
            0.0,
            0.3,
            15.8,
            "batch-feb",
            "s3://lake/bronze/yellow_tripdata_2016-02.csv",
            ingested,
        ),
        # Row 2: 2016-02 trip with unrecognized vendor=9, rate_code=99, null payment
        (
            9,
            datetime(2016, 2, 16, 17, 15, 0, tzinfo=UTC),
            datetime(2016, 2, 16, 17, 45, 0, tzinfo=UTC),
            2,
            5.0,
            99,
            "Y",
            -73.9857,
            40.7484,
            -73.7781,
            40.6413,
            None,
            22.0,
            1.0,
            0.5,
            0.0,
            5.54,
            0.3,
            29.34,
            "batch-feb",
            "s3://lake/bronze/yellow_tripdata_2016-02.csv",
            ingested,
        ),
        # Row 3: 2016-01 trip (for incremental batch_months filtering test)
        (
            1,
            datetime(2016, 1, 10, 23, 50, 0, tzinfo=UTC),
            datetime(2016, 1, 11, 0, 10, 0, tzinfo=UTC),
            1,
            3.2,
            2,
            "N",
            -73.9900,
            40.7500,
            -73.9500,
            40.7800,
            2,
            14.0,
            0.5,
            0.5,
            0.0,
            0.0,
            0.3,
            15.3,
            "batch-jan",
            "s3://lake/bronze/yellow_tripdata_2016-01.csv",
            ingested,
        ),
    ]


def test_gold_static_and_calendar_dimensions_iceberg(spark: SparkSession) -> None:
    gold = load_gold_contract()
    _, dim_tables = ensure_gold_tables(
        spark=spark,
        catalog_name="local",
        database="taxi_gold_dims_test",
        contract=gold,
    )

    seed_static_and_calendar_dimensions(
        spark=spark,
        dim_tables=dim_tables,
        seeds_path=str(DEFAULT_SEEDS_DIR),
        contract=gold,
    )
    first_counts = {name: spark.table(tbl).count() for name, tbl in dim_tables.items()}

    # Re-run MUST be idempotent
    seed_static_and_calendar_dimensions(
        spark=spark,
        dim_tables=dim_tables,
        seeds_path=str(DEFAULT_SEEDS_DIR),
        contract=gold,
    )
    second_counts = {name: spark.table(tbl).count() for name, tbl in dim_tables.items()}
    assert first_counts == second_counts
    assert first_counts["dim_time"] == 1441
    assert first_counts["dim_date"] > 1000

    for dim_name in (*STATIC_SEED_TABLES, "dim_date", "dim_time"):
        df = spark.table(dim_tables[dim_name])
        expected_schema = build_gold_dimension_schema(dim_name, contract=gold)
        assert [(f.name, f.dataType) for f in df.schema.fields] == [
            (f.name, f.dataType) for f in expected_schema.fields
        ]
        pk_col = gold.dimensions[dim_name].primary_key
        assert df.filter(f"{pk_col} = -1").count() == 1

    # Also verify dim_date / dim_time helper DFs directly
    assert build_dim_time_df(spark, contract=gold).count() == 1441
    assert (
        build_dim_date_df(spark, contract=gold).filter("date_key = 20160229").count()
        == 1
    )


def test_gold_fact_trips_location_grid_trip_id_and_unknown_mapping(
    spark: SparkSession,
) -> None:
    gold = load_gold_contract()
    silver = load_silver_contract()
    silver_schema = build_silver_clean_schema(silver)
    silver_df = spark.createDataFrame(_silver_sample_rows(), schema=silver_schema)

    # Check Spark location_key_expr matches pure-Python compute_location_key
    loc_check = silver_df.select(
        "pickup_latitude",
        "pickup_longitude",
        location_key_expr("pickup_latitude", "pickup_longitude").alias("spark_key"),
    ).collect()
    for row in loc_check:
        py_key = compute_location_key(row["pickup_latitude"], row["pickup_longitude"])
        assert row["spark_key"] == py_key

    # Check fact_trips schema, prohibited cols, trip_id parity & unknown -1 mapping
    fact_df = build_fact_trips_df(
        silver_df,
        valid_vendor_keys=(-1, 1, 2),
        valid_payment_type_keys=(-1, 1, 2, 3, 4, 5, 6),
        valid_rate_code_keys=(-1, 1, 2, 3, 4, 5, 6),
        contract=gold,
    )
    expected_fact_schema = build_gold_fact_schema(gold)
    assert [(f.name, f.dataType) for f in fact_df.schema.fields] == [
        (f.name, f.dataType) for f in expected_fact_schema.fields
    ]
    assert set(fact_df.columns).isdisjoint(set(gold.prohibited_columns))

    fact_rows = fact_df.collect()
    assert len(fact_rows) == 3

    by_pickup = {r["pickup_datetime"].day: r for r in fact_rows}
    # Row 1 (day 15): matches Python SHA-256 trip_id exactly
    feb15 = by_pickup[15]
    # Note: fact_trips renames Silver's vendor_id -> vendor_key
    hash_input = {**feb15.asDict(), "vendor_id": feb15["vendor_key"]}
    expected_id = compute_trip_id_python(hash_input, contract=gold)
    assert feb15["trip_id"] == expected_id
    assert feb15["pickup_date_key"] == 20160215
    assert feb15["dropoff_date_key"] == 20160215
    assert feb15["pickup_time_key"] == 830
    assert feb15["duration_minutes"] == pytest.approx(15.0)
    assert feb15["vendor_key"] == 2

    # Row 2 (day 16): unrecognized vendor/rate_code/null payment map to -1
    feb16 = by_pickup[16]
    assert feb16["vendor_key"] == -1
    assert feb16["rate_code_key"] == -1
    assert feb16["payment_type_key"] == -1

    # Row 3 (day 10): cross-midnight trip preserves distinct pickup/dropoff date keys
    jan10 = by_pickup[10]
    assert jan10["pickup_date_key"] == 20160110
    assert jan10["dropoff_date_key"] == 20160111
    assert jan10["pickup_time_key"] == 2350
    assert jan10["duration_minutes"] == pytest.approx(20.0)

    # dim_location contains -1 unknown row plus distinct grid cells
    dim_loc_df = build_dim_location_df(spark, fact_df, contract=gold)
    assert dim_loc_df.filter("location_key = -1").count() == 1
    assert dim_loc_df.count() >= 4

    # Verify MERGE dimension idempotency with dim_location
    _, dim_tables = ensure_gold_tables(
        spark=spark,
        catalog_name="local",
        database="taxi_gold_loc_test",
        contract=gold,
    )
    merge_gold_dimension(
        spark, dim_loc_df, dim_tables["dim_location"], "dim_location", contract=gold
    )
    count_once = spark.table(dim_tables["dim_location"]).count()
    merge_gold_dimension(
        spark, dim_loc_df, dim_tables["dim_location"], "dim_location", contract=gold
    )
    assert spark.table(dim_tables["dim_location"]).count() == count_once


def test_end_to_end_silver_to_gold_idempotency_and_reconciliation(
    spark: SparkSession,
    tmp_path: Path,
) -> None:
    silver_contract = load_silver_contract()
    silver_db = "taxi_silver_gold_e2e"
    gold_db = "taxi_gold_e2e"
    silver_clean_full, _ = ensure_silver_tables(
        spark=spark,
        catalog_name="local",
        database=silver_db,
        contract=silver_contract,
    )
    silver_df = spark.createDataFrame(
        _silver_sample_rows(),
        schema=build_silver_clean_schema(silver_contract),
    )
    silver_df.writeTo(silver_clean_full).append()

    reports_dir = tmp_path / "gold_reports"
    cfg_feb = SilverToGoldConfig(
        catalog_name="local",
        silver_database=silver_db,
        silver_clean_table="trips_clean",
        gold_database=gold_db,
        fact_table="fact_trips",
        seeds_path=str(DEFAULT_SEEDS_DIR),
        batch_months=("2016-02",),
        batch_id="gold-feb-run1",
        job_name="taxi-dev-silver-to-gold",
        job_run_id="jr_gold_e2e_1",
        reconciliation_report_path=f"{reports_dir}/",
    )

    # Run 1 (2016-02 only -> 2 rows; 2016-01 excluded)
    s1 = run_silver_to_gold(spark, cfg_feb)
    assert s1["reconciliation"]["passed"] is True
    assert s1["reconciliation"]["silver_row_count"] == 2
    assert s1["reconciliation"]["gold_row_count"] == 2
    assert all(v == 0 for v in s1["reconciliation"]["orphan_fk_counts"].values())
    assert spark.table(f"local.{gold_db}.fact_trips").count() == 2

    # Run 2 (re-run identical 2016-02 batch -> MUST be idempotent)
    cfg_feb_rerun = SilverToGoldConfig(
        catalog_name="local",
        silver_database=silver_db,
        silver_clean_table="trips_clean",
        gold_database=gold_db,
        fact_table="fact_trips",
        seeds_path=str(DEFAULT_SEEDS_DIR),
        batch_months=("2016-02",),
        batch_id="gold-feb-run2",
        job_name="taxi-dev-silver-to-gold",
        job_run_id="jr_gold_e2e_2",
        reconciliation_report_path=f"{reports_dir}/",
    )
    s2 = run_silver_to_gold(spark, cfg_feb_rerun)
    assert s2["reconciliation"]["passed"] is True
    assert spark.table(f"local.{gold_db}.fact_trips").count() == 2

    # Run 3 (all months 2016-01 + 2016-02 -> 3 total rows)
    cfg_all = SilverToGoldConfig(
        catalog_name="local",
        silver_database=silver_db,
        silver_clean_table="trips_clean",
        gold_database=gold_db,
        fact_table="fact_trips",
        seeds_path=str(DEFAULT_SEEDS_DIR),
        batch_months=("2016-01", "2016-02"),
        batch_id="gold-all-run1",
        job_name="taxi-dev-silver-to-gold",
        job_run_id="jr_gold_e2e_3",
        reconciliation_report_path=f"{reports_dir}/",
    )
    s3 = run_silver_to_gold(spark, cfg_all)
    assert s3["reconciliation"]["passed"] is True
    assert s3["reconciliation"]["silver_row_count"] == 3
    assert s3["reconciliation"]["gold_row_count"] == 3
    assert spark.table(f"local.{gold_db}.fact_trips").count() == 3

    saved = json.loads((reports_dir / "gold-all-run1.json").read_text("utf-8"))
    assert saved["passed"] is True
    assert saved["row_count_matches"] is True
    assert saved["total_amount_matches"] is True
    assert len(saved["orphan_fk_counts"]) == 8
