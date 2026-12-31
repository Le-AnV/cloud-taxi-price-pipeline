"""Contract tests for Phase 7 mart_fare_anomaly DDL and monthly PSI drift SQL."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.run_athena_marts import render_sql_template
from scripts.run_monthly_psi_drift import (
    CATEGORICAL_FEATURES_PSI,
    NUMERIC_BIN_SPECS,
    render_psi_sql,
)

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
ANOMALY_DDL = REPO_ROOT / "sql" / "athena" / "ddl" / "mart_fare_anomaly.sql"


def test_mart_fare_anomaly_ddl_is_valid_iceberg_contract() -> None:
    assert ANOMALY_DDL.exists()
    sql = render_sql_template(
        ANOMALY_DDL,
        gold_database="taxi_gold",
        data_lake_bucket="taxi-dev-lake-123456789012",
    )
    assert "CREATE TABLE IF NOT EXISTS taxi_gold.mart_fare_anomaly" in sql
    assert "PARTITIONED BY (year_month)" in sql
    assert (
        "LOCATION 's3://taxi-dev-lake-123456789012/gold/marts/mart_fare_anomaly/'"
        in sql
    )
    assert "'table_type'='ICEBERG'" in sql
    assert "'format'='parquet'" in sql
    assert "'vacuum_max_snapshot_age_seconds'='259200'" in sql
    assert "'format-version'" not in sql
    assert "${" not in sql


def test_monthly_psi_drift_sql_covers_all_9_features_in_single_scan() -> None:
    sql = render_psi_sql("taxi_gold", "2016-01")
    assert "${" not in sql
    assert "FROM taxi_gold.mart_ml_trip_features" in sql
    assert "WHERE is_clean_train_eligible = 1" in sql
    assert "CROSS JOIN UNNEST(" in sql
    assert "stable" in sql
    assert "moderate_drift" in sql
    assert "significant_drift" in sql

    for feat in (*NUMERIC_BIN_SPECS.keys(), *CATEGORICAL_FEATURES_PSI):
        assert f"'{feat}'" in sql
