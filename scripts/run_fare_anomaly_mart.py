"""Bootstrap, load, and verify taxi_gold.mart_fare_anomaly via Athena Iceberg."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_athena_marts import (  # noqa: E402
    _fetch_all_rows,
    _resolve_bucket_from_glue,
    _run_athena_query,
    _validate_identifier,
    estimate_athena_cost_usd,
    render_sql_template,
)

DDL_PATH = REPO_ROOT / "sql" / "athena" / "ddl" / "mart_fare_anomaly.sql"


def build_staging_ddl(gold_database: str, bucket: str, staging_prefix: str) -> str:
    """Build external Parquet staging table DDL matching anomaly staging output."""
    db = _validate_identifier(gold_database, label="gold_database")
    prefix = staging_prefix.strip().lstrip("/").rstrip("/") + "/"
    return f"""
CREATE EXTERNAL TABLE IF NOT EXISTS {db}.stg_mart_fare_anomaly (
  trip_id string,
  pickup_datetime_str string,
  year_month string,
  pickup_hour int,
  weekday string,
  vendor_name string,
  rate_code_name string,
  distance_bucket string,
  pickup_latitude double,
  pickup_longitude double,
  dropoff_latitude double,
  dropoff_longitude double,
  trip_distance_miles double,
  duration_minutes double,
  fare_amount double,
  predicted_fare_amount double,
  fare_residual double,
  abs_fare_residual double,
  residual_zscore double,
  isolation_score double,
  is_residual_anomaly boolean,
  is_iforest_anomaly boolean,
  anomaly_type string,
  severity string,
  scored_at_str string
)
STORED AS PARQUET
LOCATION 's3://{bucket}/{prefix}'
""".strip()


def build_load_sql(gold_database: str) -> str:
    db = _validate_identifier(gold_database, label="gold_database")
    return f"""
INSERT INTO {db}.mart_fare_anomaly (
  trip_id,
  pickup_datetime,
  year_month,
  pickup_hour,
  weekday,
  vendor_name,
  rate_code_name,
  distance_bucket,
  pickup_latitude,
  pickup_longitude,
  dropoff_latitude,
  dropoff_longitude,
  trip_distance_miles,
  duration_minutes,
  fare_amount,
  predicted_fare_amount,
  fare_residual,
  abs_fare_residual,
  residual_zscore,
  isolation_score,
  is_residual_anomaly,
  is_iforest_anomaly,
  anomaly_type,
  severity,
  scored_at
)
SELECT
  trip_id,
  CAST(pickup_datetime_str AS timestamp),
  year_month,
  pickup_hour,
  weekday,
  vendor_name,
  rate_code_name,
  distance_bucket,
  pickup_latitude,
  pickup_longitude,
  dropoff_latitude,
  dropoff_longitude,
  trip_distance_miles,
  duration_minutes,
  fare_amount,
  predicted_fare_amount,
  fare_residual,
  abs_fare_residual,
  residual_zscore,
  isolation_score,
  is_residual_anomaly,
  is_iforest_anomaly,
  anomaly_type,
  severity,
  CAST(scored_at_str AS timestamp)
FROM {db}.stg_mart_fare_anomaly
""".strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bootstrap, load, and verify taxi_gold.mart_fare_anomaly."
    )
    parser.add_argument("--workgroup", default="taxi-dev-bi")
    parser.add_argument("--gold-database", default="taxi_gold")
    parser.add_argument("--bucket", default=None)
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--staging-prefix", default="models/fare_anomaly_staging/")
    parser.add_argument("--bootstrap", action="store_true")
    parser.add_argument("--load", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)

    if not any((args.bootstrap, args.load, args.verify)):
        parser.error("Specify at least one of --bootstrap, --load, --verify")

    import boto3

    athena = boto3.client("athena", region_name=args.region)
    bucket = args.bucket
    if (args.bootstrap or args.load) and not bucket:
        glue = boto3.client("glue", region_name=args.region)
        bucket = _resolve_bucket_from_glue(glue, args.gold_database)

    db = _validate_identifier(args.gold_database, label="gold_database")
    metrics = []

    if args.bootstrap:
        ddl_sql = render_sql_template(
            DDL_PATH,
            gold_database=db,
            data_lake_bucket=str(bucket),
        )
        metrics.append(
            _run_athena_query(
                athena,
                name="bootstrap:mart_fare_anomaly",
                query=ddl_sql,
                workgroup=args.workgroup,
                database=db,
            )
        )

    if args.load:
        metrics.append(
            _run_athena_query(
                athena,
                name="drop_stg:pre",
                query=f"DROP TABLE IF EXISTS {db}.stg_mart_fare_anomaly",
                workgroup=args.workgroup,
                database=db,
            )
        )
        metrics.append(
            _run_athena_query(
                athena,
                name="create_stg:mart_fare_anomaly",
                query=build_staging_ddl(db, str(bucket), args.staging_prefix),
                workgroup=args.workgroup,
                database=db,
            )
        )
        metrics.append(
            _run_athena_query(
                athena,
                name="delete:mart_fare_anomaly",
                query=(
                    f"DELETE FROM {db}.mart_fare_anomaly WHERE year_month IS NOT NULL"
                ),
                workgroup=args.workgroup,
                database=db,
            )
        )
        metrics.append(
            _run_athena_query(
                athena,
                name="insert:mart_fare_anomaly",
                query=build_load_sql(db),
                workgroup=args.workgroup,
                database=db,
            )
        )
        metrics.append(
            _run_athena_query(
                athena,
                name="drop_stg:post",
                query=f"DROP TABLE IF EXISTS {db}.stg_mart_fare_anomaly",
                workgroup=args.workgroup,
                database=db,
            )
        )

    if args.verify:
        rec = _run_athena_query(
            athena,
            name="verify:mart_fare_anomaly",
            query=(
                f"SELECT year_month, anomaly_type, severity, COUNT(*) AS rows, "
                f"ROUND(AVG(abs_fare_residual), 2) AS avg_abs_residual "
                f"FROM {db}.mart_fare_anomaly "
                f"GROUP BY 1, 2, 3 ORDER BY 1, 4 DESC"
            ),
            workgroup=args.workgroup,
            database=db,
        )
        metrics.append(rec)
        for row in _fetch_all_rows(athena, rec["query_execution_id"]):
            print(
                f"  {row['year_month']} | {row['anomaly_type']:26s} | "
                f"{row['severity']:6s} | rows={row['rows']:>7s} | "
                f"avg_abs_res=${row['avg_abs_residual']}"
            )

    total_bytes = sum(int(m["bytes_scanned"]) for m in metrics)
    cost = estimate_athena_cost_usd(total_bytes)
    print(
        f"SUMMARY: {len(metrics)} queries executed, "
        f"{total_bytes / (1024**2):.2f} MiB scanned, est=${cost:.6f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
