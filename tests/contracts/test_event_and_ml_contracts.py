"""Contract tests for Event JSON Schemas (C4) and ML Feature/Manifest specs (C5)."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
import yaml
from backend.services.prediction_service import (
    FEATURE_CATEGORICAL_COLS,
    FEATURE_COLUMNS,
    FEATURE_NUMERIC_COLS,
)

from taxi_features.schema import (
    ALL_FEATURE_COLUMNS,
    CATEGORICAL_FEATURES,
    FEATURE_CONTRACT_VERSION,
    NUMERIC_FEATURES,
)

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
S3_EVENT_SCHEMA = REPO_ROOT / "contracts" / "events" / "s3_ingest_event.schema.json"
DQ_REPORT_SCHEMA = REPO_ROOT / "contracts" / "events" / "glue_job_dq_report.schema.json"
MODEL_MANIFEST_SCHEMA = REPO_ROOT / "contracts" / "ml" / "model_manifest.schema.json"
ML_FEATURES_CONTRACT_V2 = REPO_ROOT / "contracts" / "ml" / "fare_features_v2.yaml"
ML_FEATURES_CONTRACT_V3 = REPO_ROOT / "contracts" / "ml" / "fare_features_v3.yaml"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "schema_path",
    [S3_EVENT_SCHEMA, DQ_REPORT_SCHEMA, MODEL_MANIFEST_SCHEMA],
)
def test_json_schemas_are_valid_draft_2020_12(schema_path: Path) -> None:
    schema = _load_json(schema_path)
    jsonschema.Draft202012Validator.check_schema(schema)


def test_s3_ingest_event_schema_validation() -> None:
    schema = _load_json(S3_EVENT_SCHEMA)
    valid_event = {
        "bucket": "taxi-dev-lake-123456789012",
        "key": "bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv",
        "size": 1954892104,
        "etag": "d41d8cd98f00b204e9800998ecf8427e",
        "event_time": "2026-12-16T08:00:00Z",
    }
    jsonschema.validate(instance=valid_event, schema=schema)

    invalid_event = {**valid_event, "key": "silver/yellow_tripdata/2016-02.parquet"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=invalid_event, schema=schema)


def test_glue_job_dq_report_schema_validation() -> None:
    schema = _load_json(DQ_REPORT_SCHEMA)
    valid_report = {
        "batch_id": "2016-02-run-001",
        "source_file": (
            "s3://taxi-dev-lake-123456789012/bronze/yellow_tripdata/"
            "year=2016/month=02/yellow_tripdata_2016-02.csv"
        ),
        "job_name": "taxi-dev-bronze-to-silver",
        "job_run_id": "jr_abc123",
        "rows_in": 1000,
        "rows_clean": 980,
        "rows_rejected": 20,
        "rejected_ratio": 0.02,
        "max_rejected_ratio": 0.05,
        "reject_reason_counts": {"OUT_OF_NYC_BOUNDS": 15, "DUPLICATE_TRIP": 5},
        "passed": True,
        "generated_at": "2026-12-16T08:05:00Z",
    }
    jsonschema.validate(instance=valid_report, schema=schema)

    invalid_report = {**valid_report, "rejected_ratio": 1.5}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=invalid_report, schema=schema)


def test_model_manifest_schema_validation() -> None:
    schema = _load_json(MODEL_MANIFEST_SCHEMA)
    valid_manifest = {
        "model_name": "nyc-taxi-fare-lgbm",
        "model_version": "v1.0.0",
        "artifact_uri": "s3://taxi-dev-lake-123456789012/models/fare/v1/model.joblib",
        "feature_contract_version": "2.0.0",
        "iceberg_snapshot_id": "492837465192837465",
        "trained_at": "2026-12-16T09:00:00Z",
        "scikit_learn_version": "1.6.1",
        "metrics": {"rmse": 1.42, "mae": 0.98, "r2": 0.84},
    }
    jsonschema.validate(instance=valid_manifest, schema=schema)

    invalid_manifest = {**valid_manifest, "artifact_uri": "/local/model.pkl"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=invalid_manifest, schema=schema)


def test_ml_fare_features_v2_legacy_contract_parses() -> None:
    spec = yaml.safe_load(ML_FEATURES_CONTRACT_V2.read_text(encoding="utf-8"))
    assert spec["version"] == "2.0.0"
    assert len(spec["features"]) == 10


def test_ml_fare_features_v3_matches_shared_package_and_inference() -> None:
    spec = yaml.safe_load(ML_FEATURES_CONTRACT_V3.read_text(encoding="utf-8"))
    assert spec["version"] == FEATURE_CONTRACT_VERSION
    assert spec["timezone"] == "America/New_York"

    features = spec["features"]
    feature_names = [f["name"] for f in features]
    assert len(feature_names) == 31
    assert feature_names == list(ALL_FEATURE_COLUMNS)
    assert feature_names == FEATURE_COLUMNS

    numeric_names = [f["name"] for f in features if f["role"] == "numeric"]
    categorical_names = [f["name"] for f in features if f["role"] == "categorical"]
    assert numeric_names == list(NUMERIC_FEATURES) == FEATURE_NUMERIC_COLS
    assert categorical_names == list(CATEGORICAL_FEATURES) == FEATURE_CATEGORICAL_COLS

    by_name = {f["name"]: f for f in features}
    assert by_name["trip_distance_miles"]["unit"] == "miles"
    assert by_name["manhattan_dist"]["unit"] == "miles"
    assert by_name["haversine_dist"]["unit"] == "miles"
    assert by_name["pickup_rot_x"]["unit"] == "miles"
    assert by_name["pickup_dist_jfk"]["unit"] == "miles"
    assert by_name["weekday"]["dtype"] == "string"
    assert by_name["weekday"]["allowed_values"] == [
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    ]
