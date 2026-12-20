"""Unit tests for Phase 3 Task 2 dim_location grid, trip_id hash & fact MERGE ETL."""

from __future__ import annotations

import importlib
import sys
from datetime import UTC, datetime

import pytest

from taxi_etl.common.config import SilverToGoldConfig, parse_silver_to_gold_args
from taxi_etl.common.contracts import load_gold_contract
from taxi_etl.silver_to_gold.fact import compute_trip_id_python, parse_batch_months
from taxi_etl.silver_to_gold.iceberg import (
    build_create_fact_table_sql,
    build_merge_fact_sql,
)
from taxi_etl.silver_to_gold.location import (
    compute_grid_center,
    compute_location_key,
)


def test_task2_modules_import_without_glue_or_spark() -> None:
    for module_name in (
        "taxi_etl.silver_to_gold.location",
        "taxi_etl.silver_to_gold.fact",
        "taxi_etl.silver_to_gold.job",
    ):
        assert importlib.import_module(module_name) is not None

    assert "awsglue" not in sys.modules
    assert "pyspark" not in sys.modules


def test_location_grid_key_and_center_are_deterministic() -> None:
    # Empire State Building (40.7484, -73.9857)
    key1 = compute_location_key(40.7484, -73.9857)
    key2 = compute_location_key(40.7484, -73.9857)
    assert key1 == key2
    assert key1 > 0

    center_lat, center_lon = compute_grid_center(key1)
    assert center_lat is not None and center_lon is not None
    assert abs(center_lat - 40.7484) <= 0.0045
    assert abs(center_lon - (-73.9857)) <= 0.0060

    # Nearby point in same ~500m cell collides to same key
    assert compute_location_key(40.7485, -73.9856) == key1
    # JFK airport maps to a distinct cell
    jfk_key = compute_location_key(40.6413, -73.7781)
    assert jfk_key != key1 and jfk_key > 0

    # Null / NaN / out-of-NYC-bounds map to unknown (-1)
    assert compute_location_key(None, -73.9857) == -1
    assert compute_location_key(40.7484, None) == -1
    assert compute_location_key(float("nan"), -73.9857) == -1
    assert compute_location_key(39.0, -73.9857) == -1
    assert compute_location_key(40.7484, -71.0) == -1
    assert compute_grid_center(-1) == (None, None)


def test_compute_trip_id_python_is_stable_sha256() -> None:
    base = {
        "vendor_id": 2,
        "pickup_datetime": datetime(2016, 2, 15, 8, 30, 0, tzinfo=UTC),
        "dropoff_datetime": datetime(2016, 2, 15, 8, 45, 0, tzinfo=UTC),
        "pickup_latitude": 40.7484,
        "pickup_longitude": -73.9857,
        "dropoff_latitude": 40.7527,
        "dropoff_longitude": -73.9772,
        "passenger_count": 1,
        "total_amount": 15.8,
    }
    id1 = compute_trip_id_python(base)
    id2 = compute_trip_id_python(dict(base))
    assert id1 == id2
    assert len(id1) == 64

    changed = {**base, "total_amount": 16.8}
    assert compute_trip_id_python(changed) != id1


def test_parse_batch_months_and_silver_to_gold_args() -> None:
    assert parse_batch_months("2016-01, 2016-02,2016-01") == ("2016-01", "2016-02")
    assert parse_batch_months(None) == ()
    assert parse_batch_months(["2015-01", "2016-03"]) == ("2015-01", "2016-03")
    with pytest.raises(ValueError, match="Invalid batch_month"):
        parse_batch_months("2016-13")

    cfg = parse_silver_to_gold_args(
        [
            "--JOB_NAME",
            "taxi-dev-silver-to-gold",
            "--JOB_RUN_ID",
            "jr_gold_1",
            "--SEEDS_PATH",
            "s3://taxi-dev-lake/reference/",
            "--BATCH_MONTHS",
            "2016-01,2016-02",
            "--RECONCILIATION_REPORT_PATH",
            "s3://taxi-dev-lake/gold/_dq_reports/",
        ]
    )
    assert isinstance(cfg, SilverToGoldConfig)
    assert cfg.job_name == "taxi-dev-silver-to-gold"
    assert cfg.resolved_job_run_id == "jr_gold_1"
    assert cfg.batch_id == "jr_gold_1"
    assert cfg.seeds_path == "s3://taxi-dev-lake/reference/"
    assert cfg.batch_months == ("2016-01", "2016-02")
    assert cfg.reconciliation_report_path == "s3://taxi-dev-lake/gold/_dq_reports/"


def test_fact_trips_iceberg_ddl_and_merge_sql_exclude_prohibited_columns() -> None:
    gold = load_gold_contract()
    ddl = build_create_fact_table_sql("glue_catalog.taxi_gold.fact_trips", gold)
    assert "USING iceberg" in ddl
    assert "PARTITIONED BY (months(pickup_datetime))" in ddl
    assert "'format-version' = '2'" in ddl
    assert "'write.parquet.compression-codec' = 'zstd'" in ddl
    for col in gold.fact_columns:
        assert f"  {col.name} " in ddl
    for prohibited in gold.prohibited_columns:
        assert f"  {prohibited} " not in ddl

    merge_sql = build_merge_fact_sql(
        "glue_catalog.taxi_gold.fact_trips",
        "_gold_fact_trips_stage_abc12345",
        contract=gold,
    )
    assert "MERGE INTO glue_catalog.taxi_gold.fact_trips AS target" in merge_sql
    assert "USING _gold_fact_trips_stage_abc12345 AS source" in merge_sql
    assert "ON target.trip_id = source.trip_id" in merge_sql
    assert "WHEN NOT MATCHED THEN INSERT *" in merge_sql
