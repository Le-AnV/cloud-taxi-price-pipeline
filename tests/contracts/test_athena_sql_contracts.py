"""Contract tests for Athena SQL view, mart DDLs, refresh DMLs, and runner helpers."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts.run_athena_marts import (
    MART_NAMES,
    build_delete_month_sql,
    estimate_athena_cost_usd,
    format_month_start_exec_param,
    parse_batch_months,
    render_sql_template,
)

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
ATHENA_SQL_DIR = REPO_ROOT / "sql" / "athena"
ATHENA_DDL_DIR = ATHENA_SQL_DIR / "ddl"


def test_vw_trip_enriched_joins_all_dimensions_and_enforces_canonical_metrics() -> None:
    view_path = ATHENA_SQL_DIR / "vw_trip_enriched.sql"
    assert view_path.exists()

    sql = render_sql_template(view_path, gold_database="taxi_gold")
    assert "CREATE OR REPLACE VIEW taxi_gold.vw_trip_enriched AS" in sql
    assert "${" not in sql

    # Must join all 6 dimensions (dim_date and dim_location role-played twice)
    assert sql.count("JOIN taxi_gold.dim_date") == 2
    assert sql.count("JOIN taxi_gold.dim_location") == 2
    assert "JOIN taxi_gold.dim_time" in sql
    assert "JOIN taxi_gold.dim_vendor" in sql
    assert "JOIN taxi_gold.dim_payment_type" in sql
    assert "JOIN taxi_gold.dim_rate_code" in sql

    # Canonical weekday-only rush hour definition
    assert (
        "(NOT pd.is_weekend) AND (NOT pd.is_us_holiday) AND pt.is_rush_hour_window"
        in sql
    )

    # Row-level non-additive ratios must not appear in the enriched view
    assert "AS fare_per_mile" not in sql
    assert "AS tip_percentage" not in sql
    assert "AS card_tip_percentage" not in sql


@pytest.mark.parametrize("mart_name", MART_NAMES)
def test_mart_ddl_uses_iceberg_partition_and_vacuum_properties(mart_name: str) -> None:
    ddl_path = ATHENA_DDL_DIR / f"{mart_name}.sql"
    assert ddl_path.exists()

    sql = render_sql_template(
        ddl_path,
        gold_database="taxi_gold",
        data_lake_bucket="taxi-dev-lake-123456789012",
    )
    assert f"CREATE TABLE IF NOT EXISTS taxi_gold.{mart_name}" in sql
    assert "PARTITIONED BY (year_month)" in sql
    assert f"LOCATION 's3://taxi-dev-lake-123456789012/gold/marts/{mart_name}/'" in sql
    assert "'table_type'='ICEBERG'" in sql
    assert "'format'='parquet'" in sql
    assert "'vacuum_max_snapshot_age_seconds'='259200'" in sql
    assert "'format-version'" not in sql  # Unsupported in Athena TBLPROPERTIES
    assert "${" not in sql


@pytest.mark.parametrize("mart_name", MART_NAMES)
def test_mart_refresh_sql_prunes_partitions_and_uses_additive_ratios(
    mart_name: str,
) -> None:
    sql_path = ATHENA_SQL_DIR / f"{mart_name}.sql"
    assert sql_path.exists()

    sql = render_sql_template(sql_path, gold_database="taxi_gold")
    assert f"INSERT INTO taxi_gold.{mart_name}" in sql
    assert "FROM taxi_gold.vw_trip_enriched" in sql
    assert "${" not in sql
    assert not sql.rstrip().endswith(";")

    # Partition pruning: range predicate on pickup_datetime with 2 positional ? params
    assert sql.count("?") == 2
    where_clause = sql.split("WHERE", 1)[1].split("GROUP BY", 1)[0]
    assert "pickup_datetime >=" in where_clause
    assert "pickup_datetime <" in where_clause
    assert "date_format(" not in where_clause

    # Canonical additive-safe ratios (never AVG of row-level ratios)
    assert (
        "SUM(fare_amount) / NULLIF(SUM(trip_distance_miles), 0.0) AS fare_per_mile"
        in sql
    )
    assert (
        "100.0 * SUM(card_tip_amount) / NULLIF(SUM(card_fare_amount), 0.0) "
        "AS card_tip_percentage" in sql
    )
    assert not re.search(r"AVG\s*\(\s*(fare_per_mile|tip_percentage)", sql, re.I)


def test_run_athena_marts_helper_functions() -> None:
    assert (
        build_delete_month_sql("taxi_gold", "mart_daily_kpi", "2016-02")
        == "DELETE FROM taxi_gold.mart_daily_kpi WHERE year_month = '2016-02'"
    )
    assert format_month_start_exec_param("2016-02") == "'2016-02-01'"
    assert parse_batch_months("2015-01, 2016-01, 2015-01") == ["2015-01", "2016-01"]
    assert estimate_athena_cost_usd(1024**4) == 5.0

    with pytest.raises(ValueError, match="Unsupported mart name"):
        build_delete_month_sql("taxi_gold", "fact_trips", "2016-02")

    with pytest.raises(ValueError, match="Invalid batch month"):
        build_delete_month_sql("taxi_gold", "mart_daily_kpi", "2016-13")

    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        build_delete_month_sql("taxi_gold; DROP TABLE x", "mart_daily_kpi", "2016-02")
