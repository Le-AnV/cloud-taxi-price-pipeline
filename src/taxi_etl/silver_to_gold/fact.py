"""Star Schema v2 fact_trips transforms (hash PK, FKs, unknown mapping)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from taxi_etl.common.contracts import GoldContract, load_gold_contract
from taxi_etl.silver_to_gold.location import location_key_expr

if TYPE_CHECKING:
    from pyspark.sql import Column, DataFrame

_BATCH_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def parse_batch_months(raw: str | Sequence[str] | None) -> tuple[str, ...]:
    """Validate and normalize a comma-separated list or sequence of YYYY-MM strings."""
    if raw is None:
        return ()
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in raw if str(part).strip()]
    normalized: list[str] = []
    for item in items:
        if not _BATCH_MONTH_RE.match(item):
            raise ValueError(f"Invalid batch_month (expected YYYY-MM): {item!r}")
        if item not in normalized:
            normalized.append(item)
    return tuple(normalized)


def compute_trip_id_python(
    row: dict[str, Any],
    contract: GoldContract | None = None,
) -> str:
    """Compute the deterministic SHA-256 trip_id matching Spark's trip_id_expr."""
    gold = contract or load_gold_contract()
    parts: list[str] = []
    for col_name in gold.trip_id_hash_inputs:
        val = row.get(col_name)
        if val is None:
            parts.append("")
        elif isinstance(val, datetime):
            utc_ts = (
                val.astimezone(UTC)
                if val.tzinfo is not None
                else val.replace(tzinfo=UTC)
            )
            parts.append(utc_ts.strftime("%Y-%m-%dT%H:%M:%SZ"))
        else:
            parts.append(str(val))
    payload = "|".join(parts).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def trip_id_expr(contract: GoldContract | None = None) -> Column:
    """Spark SQL SHA-256 expression for fact_trips.trip_id from contract inputs."""
    import pyspark.sql.functions as F

    gold = contract or load_gold_contract()
    formatted_parts = []
    for col_name in gold.trip_id_hash_inputs:
        if col_name.endswith("_datetime"):
            formatted_parts.append(
                F.coalesce(
                    F.date_format(F.col(col_name), "yyyy-MM-dd'T'HH:mm:ss'Z'"),
                    F.lit(""),
                )
            )
        else:
            formatted_parts.append(
                F.coalesce(F.col(col_name).cast("string"), F.lit(""))
            )
    return F.sha2(F.concat_ws("|", *formatted_parts), 256)


def filter_silver_by_batch_months(
    silver_df: DataFrame,
    batch_months: Sequence[str] | None = None,
) -> DataFrame:
    """Filter Silver trips_clean to the requested YYYY-MM pickup_datetime months."""
    months = parse_batch_months(batch_months)
    if not months:
        return silver_df

    import pyspark.sql.functions as F

    return silver_df.filter(
        F.date_format(F.col("pickup_datetime"), "yyyy-MM").isin(list(months))
    )


def _map_to_known_key(
    col_expr: Column,
    valid_keys: Iterable[int] | None,
    unknown_key: int,
) -> Column:
    import pyspark.sql.functions as F

    int_col = col_expr.cast("int")
    if valid_keys is None:
        return F.coalesce(int_col, F.lit(unknown_key))

    allowed = [int(k) for k in valid_keys]
    if not allowed:
        return F.lit(unknown_key).cast("int")
    return F.when(int_col.isin(allowed), int_col).otherwise(F.lit(unknown_key))


def build_fact_trips_df(
    silver_df: DataFrame,
    *,
    valid_vendor_keys: Iterable[int] | None = None,
    valid_payment_type_keys: Iterable[int] | None = None,
    valid_rate_code_keys: Iterable[int] | None = None,
    valid_date_keys: Iterable[int] | None = None,
    contract: GoldContract | None = None,
) -> DataFrame:
    """Transform Silver trips_clean rows into Star Schema v2 fact_trips.

    Enforces:
    - Exact 29 contract columns (zero prohibited non-additive/redundant columns).
    - Unknown/unrecognized dimension codes mapped to ``unknown_member_key`` (-1).
    - Deduplication on ``trip_id`` so Iceberg MERGE INTO never fails on intra-batch
      collisions.
    """
    import pyspark.sql.functions as F
    from pyspark.sql.window import Window

    gold = contract or load_gold_contract()
    unknown_key = gold.unknown_member_key

    pickup_date_raw = F.date_format(F.col("pickup_datetime"), "yyyyMMdd").cast("int")
    dropoff_date_raw = F.date_format(F.col("dropoff_datetime"), "yyyyMMdd").cast("int")
    pickup_time_raw = (
        F.hour(F.col("pickup_datetime")) * F.lit(100)
        + F.minute(F.col("pickup_datetime"))
    ).cast("int")
    duration_minutes = (
        F.col("dropoff_datetime").cast("double")
        - F.col("pickup_datetime").cast("double")
    ) / F.lit(60.0)

    projected = silver_df.select(
        trip_id_expr(contract=gold).alias("trip_id"),
        _map_to_known_key(pickup_date_raw, valid_date_keys, unknown_key).alias(
            "pickup_date_key"
        ),
        _map_to_known_key(dropoff_date_raw, valid_date_keys, unknown_key).alias(
            "dropoff_date_key"
        ),
        F.coalesce(pickup_time_raw, F.lit(unknown_key)).alias("pickup_time_key"),
        location_key_expr(
            "pickup_latitude", "pickup_longitude", unknown_key=unknown_key
        ).alias("pickup_location_key"),
        location_key_expr(
            "dropoff_latitude", "dropoff_longitude", unknown_key=unknown_key
        ).alias("dropoff_location_key"),
        _map_to_known_key(F.col("vendor_id"), valid_vendor_keys, unknown_key).alias(
            "vendor_key"
        ),
        _map_to_known_key(
            F.col("payment_type"), valid_payment_type_keys, unknown_key
        ).alias("payment_type_key"),
        _map_to_known_key(
            F.col("rate_code_id"), valid_rate_code_keys, unknown_key
        ).alias("rate_code_key"),
        F.col("store_and_fwd_flag").cast("string").alias("store_and_fwd_flag"),
        F.col("pickup_datetime").cast("timestamp").alias("pickup_datetime"),
        F.col("dropoff_datetime").cast("timestamp").alias("dropoff_datetime"),
        F.col("passenger_count").cast("int").alias("passenger_count"),
        F.col("trip_distance_miles").cast("double").alias("trip_distance_miles"),
        duration_minutes.cast("double").alias("duration_minutes"),
        F.col("fare_amount").cast("double").alias("fare_amount"),
        F.col("extra_amount").cast("double").alias("extra_amount"),
        F.col("mta_tax_amount").cast("double").alias("mta_tax_amount"),
        F.col("tip_amount").cast("double").alias("tip_amount"),
        F.col("tolls_amount").cast("double").alias("tolls_amount"),
        F.col("improvement_surcharge").cast("double").alias("improvement_surcharge"),
        F.col("total_amount").cast("double").alias("total_amount"),
        F.col("pickup_latitude").cast("double").alias("pickup_latitude"),
        F.col("pickup_longitude").cast("double").alias("pickup_longitude"),
        F.col("dropoff_latitude").cast("double").alias("dropoff_latitude"),
        F.col("dropoff_longitude").cast("double").alias("dropoff_longitude"),
        F.col("batch_id").cast("string").alias("batch_id"),
        F.col("source_file").cast("string").alias("source_file"),
        F.col("ingested_at").cast("timestamp").alias("ingested_at"),
    )

    dedupe_window = Window.partitionBy("trip_id").orderBy(
        F.col("ingested_at").desc_nulls_last(),
        F.col("source_file").asc_nulls_last(),
    )
    fact_cols = gold.fact_column_names()
    return (
        projected.withColumn("_rn", F.row_number().over(dedupe_window))
        .filter(F.col("_rn") == 1)
        .select(*fact_cols)
    )
