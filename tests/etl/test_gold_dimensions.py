"""Unit tests for Phase 3 Task 1 Gold seeds, dim_date, dim_time & Iceberg DDLs."""

from __future__ import annotations

import importlib
import sys
from datetime import date
from pathlib import Path

import pytest

from taxi_etl.common.contracts import load_gold_contract
from taxi_etl.common.schemas import (
    gold_dimension_column_names,
    gold_fact_column_names,
)
from taxi_etl.silver_to_gold.dimensions import (
    DEFAULT_SEEDS_DIR,
    STATIC_SEED_TABLES,
    build_dim_date_rows,
    build_dim_time_rows,
    parse_seed_csv_rows,
    time_of_day_bucket,
    us_federal_holidays_for_year,
)
from taxi_etl.silver_to_gold.iceberg import (
    build_create_dimension_table_sql,
    build_merge_dimension_sql,
)


def test_silver_to_gold_modules_import_without_glue_or_spark() -> None:
    for module_name in (
        "taxi_etl.common.iceberg_sql",
        "taxi_etl.silver_to_gold",
        "taxi_etl.silver_to_gold.dimensions",
        "taxi_etl.silver_to_gold.iceberg",
    ):
        assert importlib.import_module(module_name) is not None

    assert "awsglue" not in sys.modules
    assert "pyspark" not in sys.modules


def test_load_gold_contract_matches_star_schema_v2() -> None:
    gold = load_gold_contract()
    assert gold.contract_id == "gold.star_schema"
    assert gold.version == "2.0.0"
    assert gold.database == "taxi_gold"
    assert gold.table_format == "iceberg"
    assert gold.unknown_member_key == -1
    assert gold.fact_partition_by == ("months(pickup_datetime)",)
    assert gold.fact_primary_key == ("trip_id",)
    assert len(gold_fact_column_names(gold)) == 29
    assert set(gold.dimensions.keys()) == {
        "dim_date",
        "dim_time",
        "dim_location",
        "dim_vendor",
        "dim_payment_type",
        "dim_rate_code",
    }
    assert set(gold.prohibited_columns).isdisjoint(set(gold_fact_column_names(gold)))


@pytest.mark.parametrize("dim_name", STATIC_SEED_TABLES)
def test_static_seed_csvs_match_contract_and_include_unknown_member(
    dim_name: str,
) -> None:
    gold = load_gold_contract()
    csv_path = DEFAULT_SEEDS_DIR / f"{dim_name}.csv"
    assert csv_path.is_file(), f"Missing seed CSV: {csv_path}"

    rows = parse_seed_csv_rows(dim_name, csv_path, contract=gold)
    pk_col = gold.dimensions[dim_name].primary_key
    by_pk = {row[pk_col]: row for row in rows}
    assert -1 in by_pk
    assert list(rows[0].keys()) == list(gold_dimension_column_names(dim_name, gold))


def test_parse_seed_csv_rejects_bad_header_duplicate_and_missing_unknown(
    tmp_path: Path,
) -> None:
    bad_header = tmp_path / "bad_header.csv"
    bad_header.write_text("id,name\n-1,Unknown\n", encoding="utf-8")
    with pytest.raises(ValueError, match="header"):
        parse_seed_csv_rows("dim_vendor", bad_header)

    dup_pk = tmp_path / "dup_pk.csv"
    dup_pk.write_text(
        "vendor_key,vendor_name\n-1,Unknown\n1,A\n1,B\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate primary key"):
        parse_seed_csv_rows("dim_vendor", dup_pk)

    no_unknown = tmp_path / "no_unknown.csv"
    no_unknown.write_text("vendor_key,vendor_name\n1,A\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unknown member key"):
        parse_seed_csv_rows("dim_vendor", no_unknown)


def test_dim_date_rows_cover_range_holidays_and_unknown_member() -> None:
    rows = build_dim_date_rows(date(2015, 1, 1), date(2016, 12, 31))
    # 2015 (365) + 2016 leap year (366) + 1 unknown = 732
    assert len(rows) == 732
    assert rows[0]["date_key"] == -1
    assert rows[0]["full_date"] is None
    assert rows[0]["month_name"] == "Unknown"
    assert rows[0]["day_name"] == "Unknown"
    assert rows[0]["is_weekend"] is False
    assert rows[0]["is_us_holiday"] is False

    by_key = {r["date_key"]: r for r in rows}
    # 2016-01-01 (Friday) = New Year's Day
    assert by_key[20160101]["is_us_holiday"] is True
    assert by_key[20160101]["day_name"] == "Friday"
    assert by_key[20160101]["is_weekend"] is False
    # 2016-02-29 (leap day, Monday)
    assert by_key[20160229]["month"] == 2
    assert by_key[20160229]["day"] == 29
    assert by_key[20160229]["day_name"] == "Monday"
    # 2016-02-06 (Saturday) = weekend
    assert by_key[20160206]["is_weekend"] is True
    assert by_key[20160206]["day_of_week"] == 6
    # Verify observed holiday rule: 2015-07-04 (Sat) observed on 2015-07-03 (Fri)
    holidays_2015 = us_federal_holidays_for_year(2015)
    assert date(2015, 7, 4) in holidays_2015
    assert date(2015, 7, 3) in holidays_2015
    assert date(2015, 11, 26) in holidays_2015  # Thanksgiving 2015

    with pytest.raises(ValueError, match="start_date"):
        build_dim_date_rows(date(2016, 2, 1), date(2016, 1, 1))


def test_dim_time_rows_1441_buckets_and_rush_hour() -> None:
    rows = build_dim_time_rows()
    assert len(rows) == 1441
    assert rows[0] == {
        "time_key": -1,
        "hour_24": None,
        "minute_of_hour": None,
        "time_of_day_bucket": "Unknown",
        "is_rush_hour_window": False,
    }

    by_key = {r["time_key"]: r for r in rows}
    assert by_key[0]["time_of_day_bucket"] == "Night"
    assert by_key[0]["is_rush_hour_window"] is False
    assert by_key[730]["time_of_day_bucket"] == "Morning"
    assert by_key[730]["is_rush_hour_window"] is True
    assert by_key[1200]["time_of_day_bucket"] == "Afternoon"
    assert by_key[1200]["is_rush_hour_window"] is False
    assert by_key[1745]["is_rush_hour_window"] is True
    assert by_key[1959]["time_of_day_bucket"] == "Evening"
    assert by_key[1959]["is_rush_hour_window"] is True
    assert by_key[2359]["is_rush_hour_window"] is False

    with pytest.raises(ValueError, match="hour_24"):
        time_of_day_bucket(24)


def test_gold_dimension_iceberg_ddl_and_merge_sql_builders() -> None:
    gold = load_gold_contract()
    for dim_name, dim_spec in gold.dimensions.items():
        ddl = build_create_dimension_table_sql(
            f"glue_catalog.taxi_gold.{dim_name}",
            dim_name,
            contract=gold,
        )
        assert "USING iceberg" in ddl
        assert "'format-version' = '2'" in ddl
        assert "'write.parquet.compression-codec' = 'zstd'" in ddl
        for col in dim_spec.columns:
            assert col.name in ddl

        merge_sql = build_merge_dimension_sql(
            f"glue_catalog.taxi_gold.{dim_name}",
            f"_gold_{dim_name}_stage",
            dim_spec.primary_key,
        )
        assert f"MERGE INTO glue_catalog.taxi_gold.{dim_name} AS target" in merge_sql
        assert f"target.{dim_spec.primary_key} = source.{dim_spec.primary_key}" in (
            merge_sql
        )
        assert "WHEN MATCHED THEN UPDATE SET *" in merge_sql
        assert "WHEN NOT MATCHED THEN INSERT *" in merge_sql
