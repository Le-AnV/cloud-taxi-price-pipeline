"""Unit tests for Phase 2 Task 2: Silver validation, DQ metrics, and Iceberg SQL."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

from taxi_etl.bronze_to_silver.iceberg import (
    build_create_clean_table_sql,
    build_create_rejected_table_sql,
    build_delete_rejected_sql,
    build_merge_clean_sql,
    qualify_table_name,
    validate_sql_identifier,
)
from taxi_etl.bronze_to_silver.validation import compute_dq_metrics
from taxi_etl.common.config import parse_bronze_to_silver_args
from taxi_etl.common.contracts import load_silver_contract

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_task2_modules_import_without_glue_or_spark() -> None:
    for module_name in (
        "taxi_etl.bronze_to_silver.validation",
        "taxi_etl.bronze_to_silver.iceberg",
        "taxi_etl.bronze_to_silver.job",
        "taxi_etl.bronze_to_silver",
    ):
        assert importlib.import_module(module_name) is not None

    assert "awsglue" not in sys.modules
    assert "pyspark" not in sys.modules


def test_silver_contract_partitions_and_catalog_config() -> None:
    silver = load_silver_contract()
    assert silver.clean_partition_by == ("months(pickup_datetime)",)
    assert silver.rejected_partition_by == ("days(ingested_at)",)
    assert len(silver.business_dedupe_key) == 9
    assert len(silver.reject_reasons) == 8

    default_cfg = parse_bronze_to_silver_args(["--INPUT_PATH", "s3://bucket/file.csv"])
    assert default_cfg.catalog_name == "glue_catalog"

    custom_cfg = parse_bronze_to_silver_args(
        ["--input-path", "sample.csv", "--catalog-name", "local"]
    )
    assert custom_cfg.catalog_name == "local"


def test_iceberg_create_table_ddls_and_identifier_validation() -> None:
    silver = load_silver_contract()
    clean_table = qualify_table_name("glue_catalog", "taxi_silver", "trips_clean")
    rejected_table = qualify_table_name("glue_catalog", "taxi_silver", "trips_rejected")

    assert clean_table == "glue_catalog.taxi_silver.trips_clean"
    assert rejected_table == "glue_catalog.taxi_silver.trips_rejected"

    clean_ddl = build_create_clean_table_sql(clean_table, contract=silver)
    assert "USING iceberg" in clean_ddl
    assert "PARTITIONED BY (months(pickup_datetime))" in clean_ddl
    assert "vendor_id INT NOT NULL" in clean_ddl
    assert "rate_code_id INT," in clean_ddl
    for col in silver.clean_columns:
        assert col.name in clean_ddl

    rejected_ddl = build_create_rejected_table_sql(rejected_table, contract=silver)
    assert "USING iceberg" in rejected_ddl
    assert "PARTITIONED BY (days(ingested_at))" in rejected_ddl
    # Non-lineage trip columns must stay nullable in trips_rejected
    assert "vendor_id INT," in rejected_ddl
    assert "pickup_datetime TIMESTAMP," in rejected_ddl
    assert "vendor_id INT NOT NULL" not in rejected_ddl
    # Lineage and reject_reason remain NOT NULL
    assert "batch_id STRING NOT NULL" in rejected_ddl
    assert "source_file STRING NOT NULL" in rejected_ddl
    assert "ingested_at TIMESTAMP NOT NULL" in rejected_ddl
    assert "reject_reason STRING NOT NULL" in rejected_ddl

    with pytest.raises(ValueError, match="Invalid SQL"):
        validate_sql_identifier("taxi_silver; DROP TABLE x")

    with pytest.raises(ValueError, match="Invalid SQL"):
        build_create_clean_table_sql("glue_catalog.taxi_silver.bad-name")


def test_iceberg_merge_and_delete_sql_builders() -> None:
    silver = load_silver_contract()
    merge_sql = build_merge_clean_sql(
        "glue_catalog.taxi_silver.trips_clean",
        "_silver_clean_stage_12345678",
        contract=silver,
    )
    assert "MERGE INTO glue_catalog.taxi_silver.trips_clean AS target" in merge_sql
    assert "USING _silver_clean_stage_12345678 AS source" in merge_sql
    assert "WHEN NOT MATCHED THEN INSERT *" in merge_sql
    for key in silver.business_dedupe_key:
        assert f"target.{key} = source.{key}" in merge_sql

    delete_by_source = build_delete_rejected_sql(
        "glue_catalog.taxi_silver.trips_rejected",
        source_file="s3://bucket/bronze/o'hare_2016-02.csv",
        batch_id="batch-1",
    )
    assert (
        delete_by_source == "DELETE FROM glue_catalog.taxi_silver.trips_rejected "
        "WHERE source_file = 's3://bucket/bronze/o''hare_2016-02.csv'"
    )

    delete_by_batch = build_delete_rejected_sql(
        "glue_catalog.taxi_silver.trips_rejected",
        batch_id="batch-1",
    )
    assert (
        delete_by_batch == "DELETE FROM glue_catalog.taxi_silver.trips_rejected "
        "WHERE batch_id = 'batch-1'"
    )

    with pytest.raises(ValueError, match="source_file or batch_id"):
        build_delete_rejected_sql("glue_catalog.taxi_silver.trips_rejected")


def test_compute_dq_metrics_conservation_and_threshold() -> None:
    metrics_ok = compute_dq_metrics(
        batch_id="batch-1",
        source_file="s3://bucket/yellow_tripdata_2016-02.csv",
        rows_clean=95,
        reject_reason_counts={"OUT_OF_NYC_BOUNDS": 3, "DUPLICATE_TRIP": 2},
    )
    assert metrics_ok.rows_in == 100
    assert metrics_ok.rows_clean == 95
    assert metrics_ok.rows_rejected == 5
    assert metrics_ok.rejected_ratio == pytest.approx(0.05)
    assert metrics_ok.passed is True

    metrics_fail = compute_dq_metrics(
        batch_id="batch-2",
        source_file="s3://bucket/yellow_tripdata_2016-02.csv",
        rows_clean=94,
        reject_reason_counts={"INVALID_FARE_AMOUNT": 6},
    )
    assert metrics_fail.rows_in == 100
    assert metrics_fail.rejected_ratio == pytest.approx(0.06)
    assert metrics_fail.passed is False

    metrics_empty = compute_dq_metrics(
        batch_id="batch-3",
        source_file="s3://bucket/empty.csv",
        rows_clean=0,
        reject_reason_counts={},
    )
    assert metrics_empty.rows_in == 0
    assert metrics_empty.rejected_ratio == 0.0
    assert metrics_empty.passed is True

    with pytest.raises(ValueError, match="Unknown reject_reason"):
        compute_dq_metrics(
            batch_id="batch-4",
            source_file="sample.csv",
            rows_clean=10,
            reject_reason_counts={"NOT_A_REAL_REASON": 1},
        )

    with pytest.raises(ValueError, match="rows_clean"):
        compute_dq_metrics(
            batch_id="batch-5",
            source_file="sample.csv",
            rows_clean=-1,
            reject_reason_counts={},
        )

    with pytest.raises(ValueError, match="must be >= 0"):
        compute_dq_metrics(
            batch_id="batch-6",
            source_file="sample.csv",
            rows_clean=10,
            reject_reason_counts={"DUPLICATE_TRIP": -2},
        )


def test_taxi_etl_has_no_coalesce_one_or_dropna() -> None:
    etl_dir = REPO_ROOT / "src" / "taxi_etl"
    py_files = sorted(etl_dir.rglob("*.py"))
    assert py_files, "Expected Python modules under src/taxi_etl"

    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        assert ".coalesce(1)" not in source, f"Found .coalesce(1) in {py_file}"
        assert ".dropna(" not in source, f"Found .dropna( in {py_file}"
