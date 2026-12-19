"""Contract-driven validity rules, deduplication, quarantine split, and DQ metrics."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import reduce
from operator import or_
from typing import TYPE_CHECKING

from taxi_etl.common.contracts import SilverContract, load_silver_contract
from taxi_etl.common.schemas import (
    silver_clean_column_names,
    silver_rejected_column_names,
)

if TYPE_CHECKING:
    from pyspark.sql import DataFrame


@dataclass(frozen=True)
class SilverSplitResult:
    """Result of splitting Silver candidates into clean and rejected DataFrames."""

    clean_df: DataFrame
    rejected_df: DataFrame


@dataclass(frozen=True)
class BatchDQMetrics:
    """Batch-level data quality metrics aligned with glue_job_dq_report.schema.json."""

    batch_id: str
    source_file: str
    rows_in: int
    rows_clean: int
    rows_rejected: int
    rejected_ratio: float
    max_rejected_ratio: float
    reject_reason_counts: dict[str, int]
    passed: bool


def compute_dq_metrics(
    batch_id: str,
    source_file: str,
    rows_clean: int,
    reject_reason_counts: Mapping[str, int],
    contract: SilverContract | None = None,
) -> BatchDQMetrics:
    """Compute batch DQ metrics and validate conservation and reason names."""
    silver = contract or load_silver_contract()

    if rows_clean < 0:
        raise ValueError(f"rows_clean must be >= 0, got {rows_clean}")

    allowed_reasons = set(silver.reject_reasons)
    normalized_counts: dict[str, int] = {}
    for reason, count in reject_reason_counts.items():
        if reason not in allowed_reasons:
            raise ValueError(
                f"Unknown reject_reason {reason!r}; allowed: {sorted(allowed_reasons)}"
            )
        if count < 0:
            raise ValueError(
                f"reject_reason count for {reason!r} must be >= 0, got {count}"
            )
        normalized_counts[reason] = int(count)

    rows_rejected = sum(normalized_counts.values())
    rows_in = rows_clean + rows_rejected
    rejected_ratio = (rows_rejected / rows_in) if rows_in > 0 else 0.0
    passed = rejected_ratio <= silver.max_rejected_ratio

    return BatchDQMetrics(
        batch_id=batch_id,
        source_file=source_file,
        rows_in=rows_in,
        rows_clean=rows_clean,
        rows_rejected=rows_rejected,
        rejected_ratio=rejected_ratio,
        max_rejected_ratio=silver.max_rejected_ratio,
        reject_reason_counts=normalized_counts,
        passed=passed,
    )


def evaluate_validity_rules(
    df: DataFrame,
    contract: SilverContract | None = None,
) -> DataFrame:
    """Evaluate Silver validity rules and attach a nullable reject_reason column.

    Rules are evaluated in the exact priority order defined in
    ``contracts/silver/trips_v1.yaml``. Rows are never dropped here.
    """
    silver = contract or load_silver_contract()
    rules = silver.validity_rules

    import pyspark.sql.functions as F

    col_types = silver.column_types()
    missing_checks = []
    for col_name in silver.required_columns():
        col_expr = F.col(col_name)
        if col_types.get(col_name) == "double":
            missing_checks.append(col_expr.isNull() | F.isnan(col_expr))
        else:
            missing_checks.append(col_expr.isNull())
    missing_required_cond = reduce(or_, missing_checks)

    duration_minutes = (
        F.col("dropoff_datetime").cast("double")
        - F.col("pickup_datetime").cast("double")
    ) / F.lit(60.0)

    lat_bounds = rules["nyc_bounding_box"]["latitude"]
    lon_bounds = rules["nyc_bounding_box"]["longitude"]
    out_of_nyc_cond = (
        (F.col("pickup_latitude") < F.lit(lat_bounds["min"]))
        | (F.col("pickup_latitude") > F.lit(lat_bounds["max"]))
        | (F.col("dropoff_latitude") < F.lit(lat_bounds["min"]))
        | (F.col("dropoff_latitude") > F.lit(lat_bounds["max"]))
        | (F.col("pickup_longitude") < F.lit(lon_bounds["min"]))
        | (F.col("pickup_longitude") > F.lit(lon_bounds["max"]))
        | (F.col("dropoff_longitude") < F.lit(lon_bounds["min"]))
        | (F.col("dropoff_longitude") > F.lit(lon_bounds["max"]))
    )

    passenger_bounds = rules["passenger_count"]
    invalid_passenger_cond = (
        F.col("passenger_count") < F.lit(passenger_bounds["min"])
    ) | (F.col("passenger_count") > F.lit(passenger_bounds["max"]))

    fare_bounds = rules["fare_amount"]
    invalid_fare_cond = (
        F.col("fare_amount") <= F.lit(fare_bounds["min_exclusive"])
    ) | (F.col("fare_amount") > F.lit(fare_bounds["max"]))

    distance_bounds = rules["trip_distance_miles"]
    invalid_distance_cond = (
        F.col("trip_distance_miles") <= F.lit(distance_bounds["min_exclusive"])
    ) | (F.col("trip_distance_miles") > F.lit(distance_bounds["max"]))

    duration_bounds = rules["duration_minutes"]
    invalid_duration_cond = (
        duration_minutes <= F.lit(duration_bounds["min_exclusive"])
    ) | (duration_minutes > F.lit(duration_bounds["max"]))

    reason_expr = F.when(missing_required_cond, F.lit("MISSING_REQUIRED_FIELD"))
    if rules.get("dropoff_after_pickup", True):
        reason_expr = reason_expr.when(
            F.col("dropoff_datetime") <= F.col("pickup_datetime"),
            F.lit("INVALID_TIMESTAMP_ORDER"),
        )
    reason_expr = (
        reason_expr.when(out_of_nyc_cond, F.lit("OUT_OF_NYC_BOUNDS"))
        .when(invalid_passenger_cond, F.lit("INVALID_PASSENGER_COUNT"))
        .when(invalid_fare_cond, F.lit("INVALID_FARE_AMOUNT"))
        .when(invalid_distance_cond, F.lit("INVALID_TRIP_DISTANCE"))
        .when(invalid_duration_cond, F.lit("INVALID_DURATION"))
        .otherwise(F.lit(None).cast("string"))
    )

    return df.withColumn("reject_reason", reason_expr)


def deduplicate_valid_rows(
    valid_df: DataFrame,
    contract: SilverContract | None = None,
) -> tuple[DataFrame, DataFrame]:
    """Deduplicate valid trips by business_dedupe_key, quarantining duplicates."""
    silver = contract or load_silver_contract()

    import pyspark.sql.functions as F
    from pyspark.sql.window import Window

    dedupe_window = Window.partitionBy(*silver.business_dedupe_key).orderBy(
        F.col("total_amount").asc_nulls_last(),
        F.col("trip_distance_miles").asc_nulls_last(),
        F.col("source_file").asc_nulls_last(),
        F.col("ingested_at").asc_nulls_last(),
    )

    ranked_df = valid_df.withColumn("_row_num", F.row_number().over(dedupe_window))
    clean_cols = silver_clean_column_names(silver)
    rejected_cols = silver_rejected_column_names(silver)

    clean_df = ranked_df.filter(F.col("_row_num") == 1).select(*clean_cols)
    dup_rejected_df = (
        ranked_df.filter(F.col("_row_num") > 1)
        .withColumn("reject_reason", F.lit("DUPLICATE_TRIP").cast("string"))
        .select(*rejected_cols)
    )
    return clean_df, dup_rejected_df


def split_clean_and_rejected(
    df: DataFrame,
    contract: SilverContract | None = None,
) -> SilverSplitResult:
    """Split standardized Silver candidates into clean and quarantined DataFrames."""
    silver = contract or load_silver_contract()

    import pyspark.sql.functions as F

    evaluated_df = evaluate_validity_rules(df, contract=silver)
    rejected_cols = silver_rejected_column_names(silver)

    invalid_df = evaluated_df.filter(F.col("reject_reason").isNotNull()).select(
        *rejected_cols
    )
    valid_candidates_df = evaluated_df.filter(F.col("reject_reason").isNull())

    clean_df, dup_rejected_df = deduplicate_valid_rows(
        valid_candidates_df,
        contract=silver,
    )
    rejected_df = invalid_df.unionByName(dup_rejected_df)
    return SilverSplitResult(clean_df=clean_df, rejected_df=rejected_df)
