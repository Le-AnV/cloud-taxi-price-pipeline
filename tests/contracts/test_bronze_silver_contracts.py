"""Contract tests for Bronze (C1) and Silver (C2) specifications."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
BRONZE_CONTRACT = REPO_ROOT / "contracts" / "bronze" / "yellow_tripdata_v1.yaml"
SILVER_CONTRACT = REPO_ROOT / "contracts" / "silver" / "trips_v1.yaml"


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_bronze_contract_columns_and_s3_key_pattern() -> None:
    bronze = _load_yaml(BRONZE_CONTRACT)
    assert bronze["contract_id"] == "bronze.yellow_tripdata"
    assert bronze["storage"]["format"] == "csv"
    assert bronze["storage"]["header"] is True
    assert len(bronze["columns"]) == 19

    names = [col["name"] for col in bronze["columns"]]
    assert len(names) == len(set(names)), "Duplicate Bronze column names found"

    pattern = re.compile(bronze["storage"]["s3_key_pattern"])
    target_files = bronze["storage"]["target_files"]
    assert len(target_files) == 4
    for key in target_files:
        assert pattern.match(key), f"Target Bronze key does not match regex: {key}"

    invalid_keys = [
        "bronze/yellow_tripdata/year=2017/month=01/yellow_tripdata_2017-01.csv",
        "bronze/yellow_tripdata/year=2016/month=13/yellow_tripdata_2016-13.csv",
        "bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.parquet",
        "silver/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv",
    ]
    for bad_key in invalid_keys:
        assert not pattern.match(bad_key), (
            f"Invalid Bronze key matched regex: {bad_key}"
        )


def test_silver_contract_covers_bronze_lineage_bounds_and_dq() -> None:
    bronze = _load_yaml(BRONZE_CONTRACT)
    silver = _load_yaml(SILVER_CONTRACT)

    assert silver["contract_id"] == "silver.trips"
    assert silver["table_format"] == "iceberg"
    assert silver["database"] == "taxi_silver"

    clean_cols = {col["name"] for col in silver["tables"]["trips_clean"]["columns"]}
    bronze_mapped = {col["silver_column"] for col in bronze["columns"]}
    assert bronze_mapped.issubset(clean_cols), (
        f"Bronze columns missing in Silver trips_clean: {bronze_mapped - clean_cols}"
    )

    required_lineage = {"batch_id", "source_file", "ingested_at"}
    assert required_lineage.issubset(clean_cols)

    rejected_extra = {
        col["name"] for col in silver["tables"]["trips_rejected"]["additional_columns"]
    }
    assert "reject_reason" in rejected_extra

    rules = silver["validity_rules"]
    assert (
        rules["nyc_bounding_box"]["latitude"]["min"]
        < rules["nyc_bounding_box"]["latitude"]["max"]
    )
    assert (
        rules["nyc_bounding_box"]["longitude"]["min"]
        < rules["nyc_bounding_box"]["longitude"]["max"]
    )
    assert rules["passenger_count"]["min"] < rules["passenger_count"]["max"]
    assert rules["fare_amount"]["min_exclusive"] < rules["fare_amount"]["max"]
    assert (
        rules["trip_distance_miles"]["min_exclusive"]
        < rules["trip_distance_miles"]["max"]
    )
    assert rules["duration_minutes"]["min_exclusive"] < rules["duration_minutes"]["max"]
    assert rules["dropoff_after_pickup"] is True

    reasons = silver["reject_reasons"]
    assert len(reasons) >= 1
    assert len(reasons) == len(set(reasons)), "Duplicate reject_reason values found"

    max_ratio = silver["data_quality"]["max_rejected_ratio"]
    assert 0.0 < max_ratio <= 1.0
