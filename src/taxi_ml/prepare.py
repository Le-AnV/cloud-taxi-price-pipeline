"""Glue 5.0 entrypoint: Gold -> mart_ml_trip_features & stratified Parquet splits."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from taxi_features.schema import ALL_FEATURE_COLUMNS, FEATURE_CONTRACT_VERSION
from taxi_features.spark import add_trip_features_spark
from taxi_ml.preprocessing import (
    PreprocessingConfig,
    classify_psi,
    compute_categorical_psi,
    compute_psi_from_proportions,
)

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession


def _parse_args(argv: list[str] | None = None) -> dict[str, Any]:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    glue_keys = [
        "JOB_NAME",
        "CATALOG_NAME",
        "GOLD_DATABASE",
        "FACT_TABLE",
        "MART_TABLE",
        "OUTPUT_DATASET_PREFIX",
        "REPORT_PREFIX",
        "TRAIN_TARGET_ROWS",
        "VAL_TARGET_ROWS",
        "TEST_TARGET_ROWS",
        "SAMPLE_SEED",
    ]
    parser = argparse.ArgumentParser(description="Prepare ML features & splits.")
    for key in glue_keys:
        parser.add_argument(f"--{key}", dest=key, default=None)
    ns, _ = parser.parse_known_args(raw_argv)
    resolved = {k: v for k, v in vars(ns).items() if v is not None}

    return {
        "job_name": resolved.get("JOB_NAME", "taxi-dev-ml-prepare"),
        "catalog_name": resolved.get("CATALOG_NAME", "glue_catalog"),
        "gold_database": resolved.get("GOLD_DATABASE", "taxi_gold"),
        "fact_table": resolved.get("FACT_TABLE", "fact_trips"),
        "mart_table": resolved.get("MART_TABLE", "mart_ml_trip_features"),
        "output_dataset_prefix": resolved["OUTPUT_DATASET_PREFIX"].rstrip("/"),
        "report_prefix": resolved["REPORT_PREFIX"].rstrip("/"),
        "train_target_rows": int(resolved.get("TRAIN_TARGET_ROWS", "2500000")),
        "val_target_rows": int(resolved.get("VAL_TARGET_ROWS", "500000")),
        "test_target_rows": int(resolved.get("TEST_TARGET_ROWS", "500000")),
        "sample_seed": int(resolved.get("SAMPLE_SEED", "42")),
    }


def _write_json_to_s3(s3_uri: str, payload: dict[str, Any]) -> None:
    import boto3

    parsed = urlparse(s3_uri)
    bucket = parsed.netloc
    key = parsed.path.lstrip("/")
    body = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    boto3.client("s3").put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="application/json",
        ServerSideEncryption="AES256",
    )


def _compute_numeric_histogram_psi(
    ref_df: DataFrame,
    cur_df: DataFrame,
    col_name: str,
    bin_edges: list[float],
) -> dict[str, Any]:
    from pyspark.sql import functions as F

    def _counts(df: DataFrame) -> list[int]:
        bucket_expr = F.lit(len(bin_edges) - 2)
        for idx in range(len(bin_edges) - 2, -1, -1):
            if idx == 0:
                bucket_expr = F.when(
                    F.col(col_name) < F.lit(bin_edges[1]), F.lit(0)
                ).otherwise(bucket_expr)
            else:
                bucket_expr = F.when(
                    (F.col(col_name) >= F.lit(bin_edges[idx]))
                    & (F.col(col_name) < F.lit(bin_edges[idx + 1])),
                    F.lit(idx),
                ).otherwise(bucket_expr)
        rows = df.groupBy(bucket_expr.alias("b")).count().collect()
        by_idx = {int(r["b"]): int(r["count"]) for r in rows if r["b"] is not None}
        return [by_idx.get(i, 0) for i in range(len(bin_edges) - 1)]

    ref_counts = _counts(ref_df)
    cur_counts = _counts(cur_df)
    psi = compute_psi_from_proportions(ref_counts, cur_counts)
    return {
        "psi": round(psi, 6),
        "status": classify_psi(psi),
        "bin_edges": [round(float(x), 4) for x in bin_edges],
    }


def _compute_categorical_drift(
    ref_df: DataFrame,
    cur_df: DataFrame,
    col_name: str,
) -> dict[str, Any]:
    ref_rows = ref_df.groupBy(col_name).count().collect()
    cur_rows = cur_df.groupBy(col_name).count().collect()
    ref_counts = {str(r[col_name]): int(r["count"]) for r in ref_rows}
    cur_counts = {str(r[col_name]): int(r["count"]) for r in cur_rows}
    psi = compute_categorical_psi(ref_counts, cur_counts)
    return {
        "psi": round(psi, 6),
        "status": classify_psi(psi),
        "reference_counts": ref_counts,
        "current_counts": cur_counts,
    }


def _stratified_sample_spark(
    df: DataFrame,
    target_rows: int,
    seed: int,
    min_stratum_rows: int = 200,
) -> tuple[DataFrame, int]:
    """Deterministic hash-based stratified sample preserving rare strata."""
    from pyspark.sql import functions as F

    strata_cols = ["year_month", "rate_code_name", "distance_bucket"]
    strata_counts = df.groupBy(*strata_cols).count().collect()
    total_rows = sum(int(r["count"]) for r in strata_counts)
    if total_rows <= target_rows or total_rows == 0:
        return df, total_rows

    base_frac = float(target_rows) / float(total_rows)
    frac_rows = []
    for r in strata_counts:
        cnt = int(r["count"])
        if cnt <= min_stratum_rows:
            frac = 1.0
        else:
            desired = max(float(min_stratum_rows), cnt * base_frac)
            frac = min(1.0, desired / float(cnt))
        frac_rows.append(
            (r["year_month"], r["rate_code_name"], r["distance_bucket"], frac)
        )

    spark = df.sparkSession
    frac_df = spark.createDataFrame(
        frac_rows,
        schema=(
            "year_month string, rate_code_name string, "
            "distance_bucket string, _sample_frac double"
        ),
    )
    sampled = (
        df.join(F.broadcast(frac_df), on=strata_cols, how="inner")
        .filter(
            (
                F.pmod(
                    F.abs(F.xxhash64(F.col("trip_id"), F.lit(seed))), F.lit(1_000_000)
                )
                / F.lit(1_000_000.0)
            )
            < F.col("_sample_frac")
        )
        .drop("_sample_frac")
    )
    return sampled, total_rows


def _build_monthly_stats(df: DataFrame) -> list[dict[str, Any]]:
    from pyspark.sql import functions as F

    rows = (
        df.groupBy("year_month")
        .agg(
            F.count("*").alias("rows"),
            F.sum(F.col("is_clean_train_eligible")).alias("clean_rows"),
            F.sum(F.when(F.col("is_metered_or_flat_rate") == 0, 1).otherwise(0)).alias(
                "negotiated_rows"
            ),
            F.avg("fare_amount").alias("fare_mean"),
            F.stddev("fare_amount").alias("fare_std"),
            F.expr("percentile_approx(fare_amount, array(0.1, 0.5, 0.9))").alias(
                "fare_quantiles"
            ),
            F.avg("trip_distance_miles").alias("dist_mean"),
            F.expr(
                "percentile_approx(trip_distance_miles, array(0.1, 0.5, 0.9))"
            ).alias("dist_quantiles"),
        )
        .orderBy("year_month")
        .collect()
    )
    stats = []
    for r in rows:
        fq = [round(float(x), 4) for x in r["fare_quantiles"]]
        dq = [round(float(x), 4) for x in r["dist_quantiles"]]
        stats.append(
            {
                "year_month": r["year_month"],
                "rows_tier1_valid": int(r["rows"]),
                "rows_tier2_clean": int(r["clean_rows"]),
                "negotiated_fare_rows": int(r["negotiated_rows"]),
                "fare_mean": round(float(r["fare_mean"]), 4),
                "fare_std": round(float(r["fare_std"] or 0.0), 4),
                "fare_p10_p50_p90": fq,
                "dist_mean": round(float(r["dist_mean"]), 4),
                "dist_p10_p50_p90": dq,
            }
        )
    return stats


def run_prepare(spark: SparkSession, args: dict[str, Any]) -> dict[str, Any]:
    from pyspark.sql import functions as F

    cfg = PreprocessingConfig()
    cat = args["catalog_name"]
    db = args["gold_database"]
    fact_fqn = f"{cat}.{db}.{args['fact_table']}"
    vendor_fqn = f"{cat}.{db}.dim_vendor"
    rate_fqn = f"{cat}.{db}.dim_rate_code"
    mart_fqn = f"{cat}.{db}.{args['mart_table']}"

    fact = spark.table(fact_fqn).alias("f")
    dim_vendor = spark.table(vendor_fqn).select("vendor_key", "vendor_name").alias("v")
    dim_rate = (
        spark.table(rate_fqn).select("rate_code_key", "rate_code_name").alias("r")
    )

    joined = (
        fact.join(
            F.broadcast(dim_vendor),
            F.col("f.vendor_key") == F.col("v.vendor_key"),
            "left",
        )
        .join(
            F.broadcast(dim_rate),
            F.col("f.rate_code_key") == F.col("r.rate_code_key"),
            "left",
        )
        .select(
            F.col("f.trip_id"),
            F.col("f.pickup_datetime"),
            F.col("f.duration_minutes"),
            F.col("f.payment_type_key"),
            F.col("f.rate_code_key"),
            F.col("f.trip_distance_miles"),
            F.col("f.pickup_latitude"),
            F.col("f.pickup_longitude"),
            F.col("f.dropoff_latitude"),
            F.col("f.dropoff_longitude"),
            F.col("f.fare_amount"),
            F.coalesce(F.col("v.vendor_name"), F.lit("Unknown")).alias("vendor_name"),
            F.coalesce(F.col("r.rate_code_name"), F.lit("Unknown")).alias(
                "rate_code_name"
            ),
        )
    )

    # Compute exact v3 features natively in Spark SQL (no Python UDFs).
    featured = add_trip_features_spark(joined)

    # Row-drop funnel conditions.
    c_pay = ~F.col("payment_type_key").isin(*cfg.excluded_payment_type_keys)
    c_rate = ~F.col("rate_code_key").isin(*cfg.excluded_rate_code_keys)
    c_fare_min = F.col("fare_amount") >= F.lit(cfg.min_fare_amount)
    c_dist = F.col("trip_distance_miles").between(
        cfg.min_trip_distance_miles, cfg.max_trip_distance_miles
    )
    c_geo = (
        F.col("pickup_latitude").between(cfg.min_latitude, cfg.max_latitude)
        & F.col("dropoff_latitude").between(cfg.min_latitude, cfg.max_latitude)
        & F.col("pickup_longitude").between(cfg.min_longitude, cfg.max_longitude)
        & F.col("dropoff_longitude").between(cfg.min_longitude, cfg.max_longitude)
        & (F.col("haversine_dist") <= F.lit(cfg.max_haversine_miles))
    )
    tier1_cond = c_pay & c_rate & c_fare_min & c_dist & c_geo

    avg_speed = F.when(
        F.col("duration_minutes") > 0.0,
        F.col("trip_distance_miles") / (F.col("duration_minutes") / F.lit(60.0)),
    )
    fare_per_mile = F.col("fare_amount") / F.col("trip_distance_miles")
    c_gps_ratio = F.col("trip_distance_miles") >= (
        F.col("haversine_dist") * F.lit(cfg.min_distance_to_haversine_ratio)
    )
    c_speed = avg_speed.between(cfg.min_avg_speed_mph, cfg.max_avg_speed_mph)
    c_fare_max = F.col("fare_amount") <= F.lit(cfg.max_clean_fare_amount)
    c_std_meter = (
        (F.col("rate_code_key") != 1)
        | (F.col("trip_distance_miles") < F.lit(cfg.std_rate_min_distance_check))
        | fare_per_mile.between(
            cfg.std_rate_min_fare_per_mile, cfg.std_rate_max_fare_per_mile
        )
    )
    tier2_cond = c_gps_ratio & c_speed & c_fare_max & c_std_meter

    funnel_row = featured.agg(
        F.count("*").alias("raw_gold_rows"),
        F.sum(F.when(~c_pay, 1).otherwise(0)).alias("dropped_payment_type"),
        F.sum(F.when(~c_rate, 1).otherwise(0)).alias("dropped_unknown_rate_code"),
        F.sum(F.when(~c_fare_min, 1).otherwise(0)).alias("dropped_fare_below_min"),
        F.sum(F.when(~c_dist, 1).otherwise(0)).alias("dropped_distance_bounds"),
        F.sum(F.when(~c_geo, 1).otherwise(0)).alias("dropped_geo_or_haversine"),
        F.sum(F.when(tier1_cond, 1).otherwise(0)).alias("tier1_valid_rows"),
        F.sum(F.when(tier1_cond & ~c_gps_ratio, 1).otherwise(0)).alias(
            "t2_flagged_gps_ratio"
        ),
        F.sum(F.when(tier1_cond & ~c_speed, 1).otherwise(0)).alias("t2_flagged_speed"),
        F.sum(F.when(tier1_cond & ~c_fare_max, 1).otherwise(0)).alias(
            "t2_flagged_fare_gt_250"
        ),
        F.sum(F.when(tier1_cond & ~c_std_meter, 1).otherwise(0)).alias(
            "t2_flagged_std_meter"
        ),
        F.sum(F.when(tier1_cond & tier2_cond, 1).otherwise(0)).alias(
            "tier2_clean_rows"
        ),
    ).first()

    year_month_col = F.date_format(F.col("pickup_datetime"), "yyyy-MM")
    split_col = (
        F.when(
            year_month_col.isin("2015-01", "2016-01")
            | ((year_month_col == "2016-02") & (F.dayofmonth("pickup_datetime") <= 14)),
            F.lit("train"),
        )
        .when(
            (year_month_col == "2016-02") & (F.dayofmonth("pickup_datetime") >= 15),
            F.lit("val"),
        )
        .otherwise(F.lit("test"))
    )
    bucket_col = (
        F.when(F.col("trip_distance_miles") < 1.0, F.lit("lt_1mi"))
        .when(F.col("trip_distance_miles") < 3.0, F.lit("1_3mi"))
        .when(F.col("trip_distance_miles") < 10.0, F.lit("3_10mi"))
        .otherwise(F.lit("gt_10mi"))
    )

    mart_cols = [
        "trip_id",
        "pickup_datetime",
        "year_month",
        "split",
        "distance_bucket",
        "is_metered_or_flat_rate",
        "is_clean_train_eligible",
        "fare_amount",
        "duration_minutes",
        *ALL_FEATURE_COLUMNS,
    ]
    mart_df = (
        featured.filter(tier1_cond)
        .withColumn("year_month", year_month_col)
        .withColumn("split", split_col)
        .withColumn("distance_bucket", bucket_col)
        .withColumn(
            "is_metered_or_flat_rate",
            F.when(F.col("rate_code_key") != 5, F.lit(1))
            .otherwise(F.lit(0))
            .cast("long"),
        )
        .withColumn(
            "is_clean_train_eligible",
            F.when(tier2_cond, F.lit(1)).otherwise(F.lit(0)).cast("long"),
        )
        .select(*mart_cols)
    )

    # Atomic replace into Iceberg mart table partitioned by year_month.
    (
        mart_df.writeTo(mart_fqn)
        .using("iceberg")
        .partitionedBy(F.col("year_month"))
        .tableProperty("format-version", "2")
        .tableProperty("write.parquet.compression-codec", "zstd")
        .createOrReplace()
    )

    snap_row = spark.sql(
        f"SELECT snapshot_id FROM {mart_fqn}.snapshots "
        "ORDER BY committed_at DESC LIMIT 1"
    ).first()
    mart_snapshot_id = str(snap_row["snapshot_id"]) if snap_row else "unknown"

    persisted_mart = spark.table(mart_fqn).cache()
    monthly_stats = _build_monthly_stats(persisted_mart)

    # PSI drift checks: 11-month gap and test month shift.
    df_2015 = persisted_mart.filter(
        (F.col("year_month") == "2015-01") & (F.col("is_clean_train_eligible") == 1)
    )
    df_2016_tv = persisted_mart.filter(
        F.col("year_month").isin("2016-01", "2016-02")
        & (F.col("is_clean_train_eligible") == 1)
    )
    df_2016_test = persisted_mart.filter(
        (F.col("year_month") == "2016-03") & (F.col("is_clean_train_eligible") == 1)
    )

    fare_bins = [2.5, 5.0, 7.0, 9.0, 11.5, 14.5, 18.5, 25.0, 40.0, 52.0, 250.0]
    dist_bins = [0.05, 0.7, 1.1, 1.6, 2.2, 3.0, 4.5, 7.0, 12.0, 20.0, 60.0]
    hour_bins = [0, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24]

    drift_report = {
        "gap_2015_01_vs_2016_01_02": {
            "fare_amount": _compute_numeric_histogram_psi(
                df_2016_tv, df_2015, "fare_amount", fare_bins
            ),
            "trip_distance_miles": _compute_numeric_histogram_psi(
                df_2016_tv, df_2015, "trip_distance_miles", dist_bins
            ),
            "pickup_hour": _compute_numeric_histogram_psi(
                df_2016_tv, df_2015, "pickup_hour", hour_bins
            ),
            "rate_code_name": _compute_categorical_drift(
                df_2016_tv, df_2015, "rate_code_name"
            ),
            "distance_bucket": _compute_categorical_drift(
                df_2016_tv, df_2015, "distance_bucket"
            ),
        },
        "shift_2016_01_02_vs_2016_03": {
            "fare_amount": _compute_numeric_histogram_psi(
                df_2016_tv, df_2016_test, "fare_amount", fare_bins
            ),
            "trip_distance_miles": _compute_numeric_histogram_psi(
                df_2016_tv, df_2016_test, "trip_distance_miles", dist_bins
            ),
            "pickup_hour": _compute_numeric_histogram_psi(
                df_2016_tv, df_2016_test, "pickup_hour", hour_bins
            ),
            "rate_code_name": _compute_categorical_drift(
                df_2016_tv, df_2016_test, "rate_code_name"
            ),
            "distance_bucket": _compute_categorical_drift(
                df_2016_tv, df_2016_test, "distance_bucket"
            ),
        },
    }

    # Export 4 deterministic stratified Parquet splits.
    out_prefix = args["output_dataset_prefix"]
    seed = args["sample_seed"]
    splits_spec = [
        (
            "train",
            persisted_mart.filter(
                (F.col("split") == "train") & (F.col("is_clean_train_eligible") == 1)
            ),
            args["train_target_rows"],
        ),
        (
            "val",
            persisted_mart.filter(
                (F.col("split") == "val") & (F.col("is_clean_train_eligible") == 1)
            ),
            args["val_target_rows"],
        ),
        (
            "test_clean",
            persisted_mart.filter(
                (F.col("split") == "test") & (F.col("is_clean_train_eligible") == 1)
            ),
            args["test_target_rows"],
        ),
        (
            "test_full_valid",
            persisted_mart.filter(F.col("split") == "test"),
            args["test_target_rows"],
        ),
    ]

    split_summary: dict[str, Any] = {}
    for split_name, split_df, target_rows in splits_spec:
        sampled_df, pool_rows = _stratified_sample_spark(
            split_df, target_rows=target_rows, seed=seed
        )
        sampled_path = f"{out_prefix}/{split_name}"
        sampled_df.repartition(8).write.mode("overwrite").option(
            "compression", "snappy"
        ).parquet(sampled_path)
        written_rows = spark.read.parquet(sampled_path).count()
        split_summary[split_name] = {
            "path": sampled_path,
            "pool_rows": int(pool_rows),
            "target_rows": int(target_rows),
            "sampled_rows": int(written_rows),
        }

    hourly_demand_fqn = f"{cat}.{db}.mart_hourly_demand"
    if spark.catalog.tableExists(hourly_demand_fqn):
        hd_path = f"{out_prefix}/hourly_demand"
        hd_df = spark.table(hourly_demand_fqn)
        hd_df.coalesce(4).write.mode("overwrite").option(
            "compression", "snappy"
        ).parquet(hd_path)
        hd_rows = spark.read.parquet(hd_path).count()
        split_summary["hourly_demand"] = {
            "path": hd_path,
            "pool_rows": int(hd_rows),
            "target_rows": int(hd_rows),
            "sampled_rows": int(hd_rows),
        }

    persisted_mart.unpersist()

    run_ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "job_name": args["job_name"],
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "feature_count": len(ALL_FEATURE_COLUMNS),
        "mart_table": mart_fqn,
        "mart_iceberg_snapshot_id": mart_snapshot_id,
        "row_funnel": {k: int(v or 0) for k, v in funnel_row.asDict().items()},
        "monthly_stats": monthly_stats,
        "psi_drift": drift_report,
        "stratified_splits": split_summary,
    }

    report_uri = f"{args['report_prefix']}/preprocessing_report_{run_ts}.json"
    metadata_uri = f"{out_prefix}/_metadata.json"
    _write_json_to_s3(report_uri, report)
    _write_json_to_s3(metadata_uri, report)
    return report


def main(argv: list[str] | None = None) -> None:
    from pyspark.sql import SparkSession

    args = _parse_args(argv)
    spark = SparkSession.builder.appName(args["job_name"]).getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        report = run_prepare(spark, args)
        print(json.dumps(report, indent=2))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
