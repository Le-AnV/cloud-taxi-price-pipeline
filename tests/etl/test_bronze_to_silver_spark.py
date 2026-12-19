"""Local PySpark & Iceberg unit/integration tests for Bronze-to-Silver ETL."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import jsonschema
import pytest

from taxi_etl.bronze_to_silver import (
    prepare_bronze_for_silver,
    read_bronze_csv,
    run_bronze_to_silver,
    split_clean_and_rejected,
)
from taxi_etl.common.config import BronzeToSilverConfig
from taxi_etl.common.contracts import load_bronze_contract, load_silver_contract
from taxi_etl.common.schemas import (
    bronze_column_names,
    build_silver_clean_schema,
    build_silver_rejected_schema,
)

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

pytestmark = pytest.mark.spark

REPO_ROOT = Path(__file__).resolve().parents[2]
DQ_REPORT_SCHEMA_PATH = (
    REPO_ROOT / "contracts" / "events" / "glue_job_dq_report.schema.json"
)


def _base_trip_row(**overrides: Any) -> dict[str, str]:
    """Return a valid NYC Yellow Taxi Bronze CSV row dictionary."""
    row: dict[str, str] = {
        "VendorID": "2",
        "tpep_pickup_datetime": "2016-02-15 08:30:00",
        "tpep_dropoff_datetime": "2016-02-15 08:45:00",
        "passenger_count": "1",
        "trip_distance": "2.5",
        "pickup_longitude": "-73.9857",
        "pickup_latitude": "40.7484",
        "RateCodeID": "1",
        "store_and_fwd_flag": "N",
        "dropoff_longitude": "-73.9772",
        "dropoff_latitude": "40.7527",
        "payment_type": "1",
        "fare_amount": "12.5",
        "extra": "0.5",
        "mta_tax": "0.5",
        "tip_amount": "2.0",
        "tolls_amount": "0.0",
        "improvement_surcharge": "0.3",
        "total_amount": "15.8",
    }
    row.update({k: str(v) for k, v in overrides.items()})
    return row


def _write_bronze_csv(
    path: Path,
    rows: list[dict[str, str]],
    *,
    use_ratecode_alias: bool = False,
) -> Path:
    """Write synthetic Bronze CSV rows with canonical or 2016 alias headers."""
    canonical_cols = list(bronze_column_names())
    headers = [
        "RatecodeID" if (use_ratecode_alias and col == "RateCodeID") else col
        for col in canonical_cols
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([row.get(col, "") for col in canonical_cols])
    return path


def test_read_bronze_csv_and_header_alias_normalization(
    spark: SparkSession,
    tmp_path: Path,
) -> None:
    bronze = load_bronze_contract()
    silver = load_silver_contract()

    csv_2015 = _write_bronze_csv(
        tmp_path / "yellow_tripdata_2015-01.csv",
        [_base_trip_row(RateCodeID="2")],
        use_ratecode_alias=False,
    )
    csv_2016 = _write_bronze_csv(
        tmp_path / "yellow_tripdata_2016-02.csv",
        [_base_trip_row(RateCodeID="3")],
        use_ratecode_alias=True,
    )

    ingested_at = datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC)

    # 1. Explicit-schema CSV reader handles both 2015 and 2016 headers
    raw_2015 = read_bronze_csv(spark, str(csv_2015), contract=bronze)
    raw_2016 = read_bronze_csv(spark, str(csv_2016), contract=bronze)
    assert tuple(raw_2015.columns) == bronze_column_names(bronze)
    assert tuple(raw_2016.columns) == bronze_column_names(bronze)

    prep_2015 = prepare_bronze_for_silver(
        raw_2015,
        batch_id="batch-2015",
        source_file=str(csv_2015),
        ingested_at=ingested_at,
        bronze_contract=bronze,
        silver_contract=silver,
    )
    row_2015 = prep_2015.collect()[0]
    assert row_2015["rate_code_id"] == 2
    assert row_2015["batch_id"] == "batch-2015"
    assert row_2015["source_file"] == str(csv_2015)

    # 2. Direct header-inferred DataFrame with 'RatecodeID' alias is normalized
    alias_df = spark.read.csv(str(csv_2016), header=True)
    assert "RatecodeID" in alias_df.columns
    prep_alias = prepare_bronze_for_silver(
        alias_df,
        batch_id="batch-2016",
        source_file=str(csv_2016),
        ingested_at=ingested_at,
        bronze_contract=bronze,
        silver_contract=silver,
    )
    row_2016 = prep_alias.collect()[0]
    assert row_2016["rate_code_id"] == 3


def test_silver_validity_rules_cover_every_reject_reason_and_schema(
    spark: SparkSession,
    tmp_path: Path,
) -> None:
    bronze = load_bronze_contract()
    silver = load_silver_contract()

    rows = [
        # Clean row #1: fully populated
        _base_trip_row(fare_amount="14.0", total_amount="17.3"),
        # Clean row #2: optional nullable columns empty (must NOT be dropped)
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 09:00:00",
            tpep_dropoff_datetime="2016-02-15 09:12:00",
            RateCodeID="",
            store_and_fwd_flag="",
            payment_type="",
            extra="",
            mta_tax="",
            tip_amount="",
            tolls_amount="",
            improvement_surcharge="",
            fare_amount="11.0",
            total_amount="11.0",
        ),
        # 1. MISSING_REQUIRED_FIELD (empty fare + out-of-bounds verifies priority)
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 10:00:00",
            tpep_dropoff_datetime="2016-02-15 10:10:00",
            pickup_latitude="0.0",
            fare_amount="",
        ),
        # 1b. MISSING_REQUIRED_FIELD via NaN double value
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 10:05:00",
            tpep_dropoff_datetime="2016-02-15 10:15:00",
            trip_distance="NaN",
        ),
        # 2. INVALID_TIMESTAMP_ORDER (dropoff <= pickup; wins over INVALID_DURATION)
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 11:00:00",
            tpep_dropoff_datetime="2016-02-15 10:55:00",
        ),
        # 3. OUT_OF_NYC_BOUNDS (dropoff latitude outside [40.5, 41.0])
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 12:00:00",
            tpep_dropoff_datetime="2016-02-15 12:15:00",
            dropoff_latitude="41.25",
        ),
        # 4. INVALID_PASSENGER_COUNT (> 6)
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 13:00:00",
            tpep_dropoff_datetime="2016-02-15 13:10:00",
            passenger_count="7",
        ),
        # 5. INVALID_FARE_AMOUNT (<= 0.0)
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 14:00:00",
            tpep_dropoff_datetime="2016-02-15 14:10:00",
            fare_amount="0.0",
        ),
        # 6. INVALID_TRIP_DISTANCE (> 200.0)
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 15:00:00",
            tpep_dropoff_datetime="2016-02-15 15:20:00",
            trip_distance="205.0",
        ),
        # 7. INVALID_DURATION (> 360 minutes)
        _base_trip_row(
            tpep_pickup_datetime="2016-02-15 01:00:00",
            tpep_dropoff_datetime="2016-02-15 07:05:00",
        ),
        # 8. DUPLICATE_TRIP (matches Clean row #1 on 9-col business_dedupe_key)
        _base_trip_row(fare_amount="14.0", total_amount="19.3"),
    ]

    csv_path = _write_bronze_csv(tmp_path / "synthetic_all_rules.csv", rows)
    raw_df = read_bronze_csv(spark, str(csv_path), contract=bronze)
    prepared_df = prepare_bronze_for_silver(
        raw_df,
        batch_id="batch-rules",
        source_file=str(csv_path),
        ingested_at=datetime(2026, 12, 19, 13, 0, 0, tzinfo=UTC),
        bronze_contract=bronze,
        silver_contract=silver,
    )
    split = split_clean_and_rejected(prepared_df, contract=silver)

    # Verify exact column names & PySpark DataTypes match contracts/silver/trips_v1.yaml
    expected_clean_schema = build_silver_clean_schema(silver)
    expected_rejected_schema = build_silver_rejected_schema(silver)
    assert [(f.name, f.dataType) for f in split.clean_df.schema.fields] == [
        (f.name, f.dataType) for f in expected_clean_schema.fields
    ]
    assert [(f.name, f.dataType) for f in split.rejected_df.schema.fields] == [
        (f.name, f.dataType) for f in expected_rejected_schema.fields
    ]

    clean_rows = split.clean_df.collect()
    rejected_rows = split.rejected_df.collect()

    assert len(clean_rows) == 2
    assert len(rejected_rows) == 9
    assert len(clean_rows) + len(rejected_rows) == len(rows)

    # Verify deterministic dedupe kept the lower total_amount (17.3 vs 19.3)
    totals = sorted(r["total_amount"] for r in clean_rows)
    assert totals == pytest.approx([11.0, 17.3])

    # Verify every reject_reason in contracts/silver/trips_v1.yaml was triggered
    counts: dict[str, int] = {}
    for row in rejected_rows:
        reason = row["reject_reason"]
        counts[reason] = counts.get(reason, 0) + 1

    assert set(counts.keys()) == set(silver.reject_reasons)
    assert counts == {
        "MISSING_REQUIRED_FIELD": 2,
        "INVALID_TIMESTAMP_ORDER": 1,
        "OUT_OF_NYC_BOUNDS": 1,
        "INVALID_PASSENGER_COUNT": 1,
        "INVALID_FARE_AMOUNT": 1,
        "INVALID_TRIP_DISTANCE": 1,
        "INVALID_DURATION": 1,
        "DUPLICATE_TRIP": 1,
    }


def test_end_to_end_iceberg_idempotency_multi_file_and_dq_report(
    spark: SparkSession,
    tmp_path: Path,
) -> None:
    dq_schema = json.loads(DQ_REPORT_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(
        dq_schema,
        format_checker=jsonschema.FormatChecker(),
    )

    # File 1: 20 clean rows (including 1 stray 2016-01 pickup timestamp) + 1 rejected
    file1_rows = [
        _base_trip_row(
            tpep_pickup_datetime=f"2016-02-10 08:{i:02d}:00",
            tpep_dropoff_datetime=f"2016-02-10 08:{i + 10:02d}:00",
            fare_amount=f"{10.0 + i * 0.5:.1f}",
            total_amount=f"{12.0 + i * 0.5:.1f}",
        )
        for i in range(19)
    ]
    file1_rows.append(
        # Stray out-of-month pickup row (2016-01 inside 2016-02 file)
        _base_trip_row(
            tpep_pickup_datetime="2016-01-31 23:55:00",
            tpep_dropoff_datetime="2016-02-01 00:10:00",
            fare_amount="15.0",
            total_amount="18.0",
        )
    )
    file1_rows.append(
        _base_trip_row(
            tpep_pickup_datetime="2016-02-10 09:00:00",
            tpep_dropoff_datetime="2016-02-10 09:10:00",
            passenger_count="0",
        )
    )
    csv1 = _write_bronze_csv(tmp_path / "yellow_tripdata_2016-02_part1.csv", file1_rows)

    # File 2 (same month): 1 new clean row + 1 overlap with File 1 + 1 rejected
    file2_rows = [
        _base_trip_row(
            tpep_pickup_datetime="2016-02-20 14:00:00",
            tpep_dropoff_datetime="2016-02-20 14:20:00",
            fare_amount="22.0",
            total_amount="26.0",
        ),
        # Exact overlap with first trip in File 1 (must be deduped by MERGE INTO)
        file1_rows[0],
        _base_trip_row(
            tpep_pickup_datetime="2016-02-20 15:00:00",
            tpep_dropoff_datetime="2016-02-20 15:10:00",
            fare_amount="-5.0",
        ),
    ]
    csv2 = _write_bronze_csv(tmp_path / "yellow_tripdata_2016-02_part2.csv", file2_rows)

    import boto3
    from moto import mock_aws

    silver = load_silver_contract()
    db_name = "taxi_silver_e2e"
    clean_table = f"local.{db_name}.trips_clean"
    rejected_table = f"local.{db_name}.trips_rejected"

    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        bucket = "taxi-test-lake-123456789012"
        s3.create_bucket(Bucket=bucket)

        # Run 1 on File 1
        cfg1 = BronzeToSilverConfig(
            input_path=str(csv1),
            catalog_name="local",
            silver_database=db_name,
            batch_id="batch-file1-run1",
            job_name="taxi-dev-bronze-to-silver",
            job_run_id="jr_test_001",
            dq_report_path=f"s3://{bucket}/silver/_dq_reports/",
        )
        m1 = run_bronze_to_silver(
            spark=spark,
            config=cfg1,
            ingested_at=datetime(2026, 12, 19, 14, 0, 0, tzinfo=UTC),
            generated_at=datetime(2026, 12, 19, 14, 1, 0, tzinfo=UTC),
            s3_client=s3,
        )
        assert m1.rows_in == 21
        assert m1.rows_clean == 20
        assert m1.rows_rejected == 1
        assert m1.passed is True

        # Verify Iceberg table schemas match contract
        clean_tbl_df = spark.table(clean_table)
        rejected_tbl_df = spark.table(rejected_table)
        assert [(f.name, f.dataType) for f in clean_tbl_df.schema.fields] == [
            (f.name, f.dataType) for f in build_silver_clean_schema(silver).fields
        ]
        assert [(f.name, f.dataType) for f in rejected_tbl_df.schema.fields] == [
            (f.name, f.dataType) for f in build_silver_rejected_schema(silver).fields
        ]
        assert clean_tbl_df.count() == 20
        assert rejected_tbl_df.count() == 1

        # Verify emitted S3 DQ report validates against C4 JSON Schema
        obj = s3.get_object(
            Bucket=bucket,
            Key="silver/_dq_reports/batch-file1-run1.json",
        )
        report1 = json.loads(obj["Body"].read().decode("utf-8"))
        validator.validate(report1)
        assert report1["passed"] is True
        assert report1["rows_in"] == 21
        assert report1["reject_reason_counts"] == {"INVALID_PASSENGER_COUNT": 1}

        # Run 2 (re-run identical File 1): counts MUST stay identical (idempotent)
        cfg1_rerun = BronzeToSilverConfig(
            input_path=str(csv1),
            catalog_name="local",
            silver_database=db_name,
            batch_id="batch-file1-run2",
            job_name="taxi-dev-bronze-to-silver",
            job_run_id="jr_test_002",
            dq_report_path=str(tmp_path / "dq_reports") + "/",
        )
        m1_rerun = run_bronze_to_silver(
            spark=spark,
            config=cfg1_rerun,
            ingested_at=datetime(2026, 12, 19, 14, 5, 0, tzinfo=UTC),
            generated_at=datetime(2026, 12, 19, 14, 6, 0, tzinfo=UTC),
        )
        assert m1_rerun.rows_clean == 20
        assert spark.table(clean_table).count() == 20
        assert spark.table(rejected_table).count() == 1
        local_report = json.loads(
            (tmp_path / "dq_reports" / "batch-file1-run2.json").read_text(
                encoding="utf-8"
            )
        )
        validator.validate(local_report)

        # Run 3 (File 2 in same month): preserves File 1 rows + adds 1 new clean row
        cfg2 = BronzeToSilverConfig(
            input_path=str(csv2),
            catalog_name="local",
            silver_database=db_name,
            batch_id="batch-file2-run1",
            job_name="taxi-dev-bronze-to-silver",
            job_run_id="jr_test_003",
            dq_report_path=f"s3://{bucket}/silver/_dq_reports/",
        )
        m2 = run_bronze_to_silver(
            spark=spark,
            config=cfg2,
            ingested_at=datetime(2026, 12, 19, 14, 10, 0, tzinfo=UTC),
            generated_at=datetime(2026, 12, 19, 14, 11, 0, tzinfo=UTC),
            s3_client=s3,
        )
        assert m2.rows_in == 3
        assert m2.rows_clean == 2
        assert m2.rows_rejected == 1
        assert m2.passed is False  # 1/3 = 0.333 > 0.05
        # 20 from File 1 + 1 new from File 2 (overlap deduped by MERGE INTO)
        assert spark.table(clean_table).count() == 21
        # 1 rejected from File 1 + 1 rejected from File 2
        assert spark.table(rejected_table).count() == 2
