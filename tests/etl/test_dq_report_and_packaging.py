"""Unit tests for Task 3 DQ report emission, Glue CLI args, and packaging."""

from __future__ import annotations

import importlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from taxi_etl.bronze_to_silver.dq_report import (
    build_dq_report_payload,
    parse_s3_uri,
    resolve_dq_report_path,
    write_dq_report,
)
from taxi_etl.bronze_to_silver.validation import BatchDQMetrics, compute_dq_metrics
from taxi_etl.common.config import BronzeToSilverConfig, parse_bronze_to_silver_args
from taxi_etl.common.contracts import (
    load_bronze_contract,
    load_silver_contract,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DQ_REPORT_SCHEMA_PATH = (
    REPO_ROOT / "contracts" / "events" / "glue_job_dq_report.schema.json"
)


class _RecordingS3Client:
    """Minimal S3 client stub capturing put_object calls without boto3."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"ETag": '"test-etag"'}


def test_dq_report_module_imports_without_glue_spark_or_boto3() -> None:
    mod = importlib.import_module("taxi_etl.bronze_to_silver.dq_report")
    assert mod is not None
    assert "awsglue" not in sys.modules
    assert "pyspark" not in sys.modules
    assert "boto3" not in sys.modules


def test_build_dq_report_payload_validates_against_c4_json_schema() -> None:
    schema = json.loads(DQ_REPORT_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(
        schema,
        format_checker=jsonschema.FormatChecker(),
    )

    metrics_pass = compute_dq_metrics(
        batch_id="2016-02-run-001",
        source_file=(
            "s3://taxi-dev-lake-123456789012/bronze/yellow_tripdata/"
            "year=2016/month=02/yellow_tripdata_2016-02.csv"
        ),
        rows_clean=975,
        reject_reason_counts={
            "OUT_OF_NYC_BOUNDS": 15,
            "DUPLICATE_TRIP": 10,
        },
    )
    payload_pass = build_dq_report_payload(
        metrics_pass,
        job_name="taxi-dev-bronze-to-silver",
        job_run_id="jr_abc123",
        generated_at=datetime(2026, 12, 19, 17, 30, 45, 123456, tzinfo=UTC),
    )
    validator.validate(payload_pass)
    assert payload_pass["rows_in"] == 1000
    assert payload_pass["rows_clean"] == 975
    assert payload_pass["rows_rejected"] == 25
    assert payload_pass["rejected_ratio"] == pytest.approx(0.025)
    assert payload_pass["max_rejected_ratio"] == pytest.approx(0.05)
    assert payload_pass["passed"] is True
    assert payload_pass["generated_at"] == "2026-12-19T17:30:45Z"
    assert list(payload_pass["reject_reason_counts"].keys()) == [
        "DUPLICATE_TRIP",
        "OUT_OF_NYC_BOUNDS",
    ]

    metrics_fail = compute_dq_metrics(
        batch_id="2016-02-run-002",
        source_file="s3://taxi-dev-lake-123456789012/bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv",
        rows_clean=90,
        reject_reason_counts={"INVALID_FARE_AMOUNT": 10},
    )
    payload_fail = build_dq_report_payload(
        metrics_fail,
        job_name="taxi-dev-bronze-to-silver",
        job_run_id="jr_def456",
        generated_at=datetime(2026, 12, 19, 18, 0, 0, tzinfo=UTC),
    )
    validator.validate(payload_fail)
    assert payload_fail["passed"] is False


def test_build_dq_report_payload_rejects_invalid_inputs() -> None:
    valid_metrics = compute_dq_metrics(
        batch_id="b1",
        source_file="sample.csv",
        rows_clean=10,
        reject_reason_counts={},
    )
    with pytest.raises(ValueError, match="job_name"):
        build_dq_report_payload(valid_metrics, job_name=" ", job_run_id="jr_1")
    with pytest.raises(ValueError, match="job_run_id"):
        build_dq_report_payload(valid_metrics, job_name="job", job_run_id="")

    broken_metrics = BatchDQMetrics(
        batch_id="b1",
        source_file="sample.csv",
        rows_in=99,
        rows_clean=10,
        rows_rejected=1,
        rejected_ratio=0.01,
        max_rejected_ratio=0.05,
        reject_reason_counts={"DUPLICATE_TRIP": 1},
        passed=True,
    )
    with pytest.raises(ValueError, match="Conservation rule"):
        build_dq_report_payload(broken_metrics, job_name="job", job_run_id="jr_1")


def test_parse_s3_uri_and_resolve_dq_report_path(tmp_path: Path) -> None:
    assert parse_s3_uri("s3://my-bucket/silver/_dq_reports/b1.json") == (
        "my-bucket",
        "silver/_dq_reports/b1.json",
    )
    for bad_uri in (
        "https://my-bucket/a.json",
        "s3://my-bucket",
        "s3://my-bucket/",
        "s3://my-bucket/prefix/",
        "s3:///key.json",
    ):
        with pytest.raises(ValueError):
            parse_s3_uri(bad_uri)

    assert (
        resolve_dq_report_path("s3://lake/silver/_dq_reports/", "2016-02-run-001")
        == "s3://lake/silver/_dq_reports/2016-02-run-001.json"
    )
    assert (
        resolve_dq_report_path(
            "s3://lake/silver/_dq_reports/custom.json", "2016-02-run-001"
        )
        == "s3://lake/silver/_dq_reports/custom.json"
    )
    assert resolve_dq_report_path(str(tmp_path), "batch_1") == str(
        tmp_path / "batch_1.json"
    )
    with pytest.raises(ValueError, match="Invalid batch_id"):
        resolve_dq_report_path("s3://lake/silver/_dq_reports/", "../escape")


def test_write_dq_report_to_local_and_s3(tmp_path: Path) -> None:
    schema = json.loads(DQ_REPORT_SCHEMA_PATH.read_text(encoding="utf-8"))
    metrics = compute_dq_metrics(
        batch_id="batch-local-1",
        source_file="s3://lake/bronze/yellow_tripdata/year=2015/month=01/yellow_tripdata_2015-01.csv",
        rows_clean=100,
        reject_reason_counts={"INVALID_DURATION": 2},
    )
    payload = build_dq_report_payload(
        metrics,
        job_name="taxi-dev-bronze-to-silver",
        job_run_id="jr_local",
        generated_at=datetime(2026, 12, 19, 17, 45, 0, tzinfo=UTC),
    )

    local_target = tmp_path / "nested" / "dq.json"
    written_local = write_dq_report(payload, str(local_target))
    assert written_local == str(local_target)
    loaded_local = json.loads(local_target.read_text(encoding="utf-8"))
    jsonschema.validate(instance=loaded_local, schema=schema)
    assert loaded_local == payload

    s3_stub = _RecordingS3Client()
    s3_uri = "s3://taxi-dev-lake-123456789012/silver/_dq_reports/batch-local-1.json"
    written_s3 = write_dq_report(payload, s3_uri, s3_client=s3_stub)
    assert written_s3 == s3_uri
    assert len(s3_stub.calls) == 1
    call = s3_stub.calls[0]
    assert call["Bucket"] == "taxi-dev-lake-123456789012"
    assert call["Key"] == "silver/_dq_reports/batch-local-1.json"
    assert call["ContentType"] == "application/json"
    loaded_s3 = json.loads(call["Body"].decode("utf-8"))
    jsonschema.validate(instance=loaded_s3, schema=schema)
    assert loaded_s3 == payload


def test_parse_bronze_to_silver_args_supports_glue_booleans_and_job_metadata() -> None:
    cfg_true = parse_bronze_to_silver_args(
        [
            "--JOB_NAME",
            "taxi-dev-bronze-to-silver",
            "--JOB_RUN_ID",
            "jr_999",
            "--INPUT_PATH",
            "s3://lake/bronze/yellow_tripdata/year=2016/month=03/yellow_tripdata_2016-03.csv",
            "--DQ_REPORT_PATH",
            "s3://lake/silver/_dq_reports/",
            "--VALIDATE_BRONZE_KEY",
            "true",
        ]
    )
    assert cfg_true.job_name == "taxi-dev-bronze-to-silver"
    assert cfg_true.job_run_id == "jr_999"
    assert cfg_true.resolved_job_run_id == "jr_999"
    assert cfg_true.batch_id == "jr_999"
    assert cfg_true.validate_bronze_key is True

    cfg_false = parse_bronze_to_silver_args(
        [
            "--INPUT_PATH",
            "/tmp/sample.csv",
            "--BATCH_ID",
            "b-explicit",
            "--VALIDATE_BRONZE_KEY",
            "false",
        ]
    )
    assert cfg_false.batch_id == "b-explicit"
    assert cfg_false.job_run_id is None
    assert cfg_false.resolved_job_run_id == "b-explicit"
    assert cfg_false.validate_bronze_key is False

    cfg_flag = parse_bronze_to_silver_args(
        ["--input-path", "/tmp/sample.csv", "--validate-bronze-key"]
    )
    assert cfg_flag.validate_bronze_key is True

    with pytest.raises(ValueError, match="Invalid boolean"):
        parse_bronze_to_silver_args(
            ["--INPUT_PATH", "/tmp/sample.csv", "--VALIDATE_BRONZE_KEY", "maybe"]
        )

    with pytest.raises(ValueError, match="job_run_id"):
        BronzeToSilverConfig(input_path="/tmp/sample.csv", job_run_id="  ")


def test_contract_loader_supports_flat_extra_files_and_bundled_zip_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Flat directory layout (simulating AWS Glue --extra-files directory)
    flat_dir = tmp_path / "flat_contracts"
    flat_dir.mkdir()
    bronze_src = REPO_ROOT / "contracts" / "bronze" / "yellow_tripdata_v1.yaml"
    silver_src = REPO_ROOT / "contracts" / "silver" / "trips_v1.yaml"
    (flat_dir / "yellow_tripdata_v1.yaml").write_text(
        bronze_src.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (flat_dir / "trips_v1.yaml").write_text(
        silver_src.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    assert load_bronze_contract(contracts_dir=flat_dir).contract_id == (
        "bronze.yellow_tripdata"
    )
    assert load_silver_contract(contracts_dir=flat_dir).contract_id == "silver.trips"

    # 2. Bundled pkgutil fallback (simulating taxi_etl.zip on AWS Glue)
    import taxi_etl.common.contracts as contracts_mod

    monkeypatch.delenv("TAXI_ETL_CONTRACTS_DIR", raising=False)
    monkeypatch.setattr(
        contracts_mod,
        "DEFAULT_CONTRACTS_DIR",
        tmp_path / "nonexistent_contracts",
    )
    monkeypatch.chdir(tmp_path)

    bundle_map = {
        "_contracts/bronze/yellow_tripdata_v1.yaml": bronze_src.read_bytes(),
        "_contracts/silver/trips_v1.yaml": silver_src.read_bytes(),
    }
    monkeypatch.setattr(
        contracts_mod.pkgutil,
        "get_data",
        lambda package, resource: (
            bundle_map.get(resource) if package == "taxi_etl" else None
        ),
    )

    assert load_bronze_contract().contract_id == "bronze.yellow_tripdata"
    assert load_silver_contract().contract_id == "silver.trips"
