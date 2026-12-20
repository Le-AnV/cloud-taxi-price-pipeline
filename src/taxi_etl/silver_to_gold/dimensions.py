"""Pure-Python and PySpark builders for Gold Star Schema v2 static & calendar dims."""

from __future__ import annotations

import calendar
import csv
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from taxi_etl.common.contracts import GoldContract, load_gold_contract
from taxi_etl.common.schemas import build_gold_dimension_schema

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession

DEFAULT_SEEDS_DIR = Path(__file__).resolve().parents[3] / "seeds"
DEFAULT_DATE_START = date(2014, 1, 1)
DEFAULT_DATE_END = date(2017, 12, 31)
RUSH_HOUR_24_VALUES = frozenset({7, 8, 9, 16, 17, 18, 19})

STATIC_SEED_TABLES: tuple[str, ...] = (
    "dim_vendor",
    "dim_payment_type",
    "dim_rate_code",
)


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    """Return the nth occurrence (1-indexed) of weekday (Mon=0..Sun=6) in a month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    """Return the last occurrence of weekday (Mon=0..Sun=6) in a month."""
    last_day = calendar.monthrange(year, month)[1]
    last = date(year, month, last_day)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def _observed_date(holiday: date) -> date:
    """Apply US OPM federal holiday observation rule (Sat->Fri, Sun->Mon)."""
    if holiday.weekday() == 5:  # Saturday
        return holiday - timedelta(days=1)
    if holiday.weekday() == 6:  # Sunday
        return holiday + timedelta(days=1)
    return holiday


def us_federal_holidays_for_year(year: int) -> frozenset[date]:
    """Return US federal holiday dates (actual and observed) for a given year.

    Covers the 10 federal holidays active during the 2015-2016 TLC dataset scope:
    New Year's Day, MLK Jr. Day, Presidents' Day, Memorial Day, Independence Day,
    Labor Day, Columbus Day, Veterans Day, Thanksgiving, and Christmas Day.
    """
    fixed_holidays = (
        date(year, 1, 1),  # New Year's Day
        date(year, 7, 4),  # Independence Day
        date(year, 11, 11),  # Veterans Day
        date(year, 12, 25),  # Christmas Day
    )
    floating_holidays = (
        _nth_weekday_of_month(year, 1, 0, 3),  # MLK Jr. Day (3rd Mon Jan)
        _nth_weekday_of_month(year, 2, 0, 3),  # Presidents' Day (3rd Mon Feb)
        _last_weekday_of_month(year, 5, 0),  # Memorial Day (last Mon May)
        _nth_weekday_of_month(year, 9, 0, 1),  # Labor Day (1st Mon Sep)
        _nth_weekday_of_month(year, 10, 0, 2),  # Columbus Day (2nd Mon Oct)
        _nth_weekday_of_month(year, 11, 3, 4),  # Thanksgiving (4th Thu Nov)
    )
    holidays: set[date] = set()
    for d in fixed_holidays:
        holidays.add(d)
        holidays.add(_observed_date(d))
    holidays.update(floating_holidays)
    return frozenset(holidays)


def build_dim_date_rows(
    start_date: date = DEFAULT_DATE_START,
    end_date: date = DEFAULT_DATE_END,
    *,
    unknown_key: int = -1,
) -> list[dict[str, Any]]:
    """Generate dim_date rows for [start_date, end_date] plus the -1 unknown row."""
    if start_date > end_date:
        raise ValueError(f"start_date ({start_date}) must be <= end_date ({end_date})")

    rows: list[dict[str, Any]] = [
        {
            "date_key": unknown_key,
            "full_date": None,
            "year": None,
            "quarter": None,
            "month": None,
            "month_name": "Unknown",
            "day": None,
            "day_of_week": None,
            "day_name": "Unknown",
            "is_weekend": False,
            "is_us_holiday": False,
        }
    ]

    holiday_cache: dict[int, frozenset[date]] = {}
    for year in range(start_date.year - 1, end_date.year + 2):
        holiday_cache[year] = us_federal_holidays_for_year(year)
    all_holidays: set[date] = set().union(*holiday_cache.values())

    current = start_date
    while current <= end_date:
        iso_weekday = current.isoweekday()  # 1=Mon .. 7=Sun
        rows.append(
            {
                "date_key": current.year * 10000 + current.month * 100 + current.day,
                "full_date": current,
                "year": current.year,
                "quarter": (current.month - 1) // 3 + 1,
                "month": current.month,
                "month_name": calendar.month_name[current.month],
                "day": current.day,
                "day_of_week": iso_weekday,
                "day_name": calendar.day_name[current.weekday()],
                "is_weekend": iso_weekday in (6, 7),
                "is_us_holiday": current in all_holidays,
            }
        )
        current += timedelta(days=1)

    return rows


def time_of_day_bucket(hour_24: int) -> str:
    """Map an hour (0..23) to a canonical day-part label."""
    if 0 <= hour_24 <= 5:
        return "Night"
    if 6 <= hour_24 <= 11:
        return "Morning"
    if 12 <= hour_24 <= 17:
        return "Afternoon"
    if 18 <= hour_24 <= 23:
        return "Evening"
    raise ValueError(f"hour_24 must be in [0, 23], got {hour_24}")


def build_dim_time_rows(*, unknown_key: int = -1) -> list[dict[str, Any]]:
    """Generate all 1,440 minute-of-day dim_time rows plus the -1 unknown row."""
    rows: list[dict[str, Any]] = [
        {
            "time_key": unknown_key,
            "hour_24": None,
            "minute_of_hour": None,
            "time_of_day_bucket": "Unknown",
            "is_rush_hour_window": False,
        }
    ]
    for hour in range(24):
        bucket = time_of_day_bucket(hour)
        rush = hour in RUSH_HOUR_24_VALUES
        for minute in range(60):
            rows.append(
                {
                    "time_key": hour * 100 + minute,
                    "hour_24": hour,
                    "minute_of_hour": minute,
                    "time_of_day_bucket": bucket,
                    "is_rush_hour_window": rush,
                }
            )
    return rows


def parse_seed_csv_rows(
    dim_name: str,
    csv_path: Path,
    contract: GoldContract | None = None,
) -> list[dict[str, Any]]:
    """Read and validate a static dimension CSV seed against the Gold contract."""
    gold = contract or load_gold_contract()
    if dim_name not in gold.dimensions:
        raise ValueError(f"Unknown Gold dimension: {dim_name!r}")
    dim = gold.dimensions[dim_name]
    expected_cols = list(dim.column_names())
    pk_col = dim.primary_key
    col_types = {col.name: col.data_type for col in dim.columns}

    rows: list[dict[str, Any]] = []
    seen_pks: set[int] = set()
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != expected_cols:
            raise ValueError(
                f"Seed CSV {csv_path} header {reader.fieldnames!r} does not match "
                f"contract columns {expected_cols!r}"
            )
        for raw_row in reader:
            parsed: dict[str, Any] = {}
            for col_name in expected_cols:
                raw_val = raw_row[col_name]
                if col_types[col_name] in ("int", "bigint"):
                    parsed[col_name] = int(raw_val)
                else:
                    parsed[col_name] = raw_val.strip()
            pk_val = parsed[pk_col]
            if pk_val in seen_pks:
                raise ValueError(
                    f"Duplicate primary key {pk_val!r} in seed CSV {csv_path}"
                )
            seen_pks.add(pk_val)
            rows.append(parsed)

    if gold.unknown_member_key not in seen_pks:
        raise ValueError(
            f"Seed CSV {csv_path} must include unknown member key "
            f"{gold.unknown_member_key}"
        )
    return rows


def build_dim_date_df(
    spark: SparkSession,
    start_date: date = DEFAULT_DATE_START,
    end_date: date = DEFAULT_DATE_END,
    contract: GoldContract | None = None,
) -> DataFrame:
    """Build the Spark DataFrame for taxi_gold.dim_date."""
    gold = contract or load_gold_contract()
    schema = build_gold_dimension_schema("dim_date", contract=gold)
    rows = build_dim_date_rows(
        start_date=start_date,
        end_date=end_date,
        unknown_key=gold.unknown_member_key,
    )
    ordered = [tuple(row[col.name] for col in schema.fields) for row in rows]
    return spark.createDataFrame(ordered, schema=schema)


def build_dim_time_df(
    spark: SparkSession,
    contract: GoldContract | None = None,
) -> DataFrame:
    """Build the Spark DataFrame for taxi_gold.dim_time (1,441 rows)."""
    gold = contract or load_gold_contract()
    schema = build_gold_dimension_schema("dim_time", contract=gold)
    rows = build_dim_time_rows(unknown_key=gold.unknown_member_key)
    ordered = [tuple(row[col.name] for col in schema.fields) for row in rows]
    return spark.createDataFrame(ordered, schema=schema)


def load_static_seed_df(
    spark: SparkSession,
    dim_name: str,
    seed_uri_or_path: str,
    contract: GoldContract | None = None,
) -> DataFrame:
    """Read a static dimension seed CSV (local or s3://) with explicit Gold schema."""
    gold = contract or load_gold_contract()
    if dim_name not in STATIC_SEED_TABLES:
        raise ValueError(
            f"dim_name must be one of {STATIC_SEED_TABLES}, got {dim_name!r}"
        )
    schema = build_gold_dimension_schema(dim_name, contract=gold)
    df = spark.read.csv(
        path=seed_uri_or_path.strip(),
        schema=schema,
        header=True,
        mode="FAILFAST",
    )
    return df
