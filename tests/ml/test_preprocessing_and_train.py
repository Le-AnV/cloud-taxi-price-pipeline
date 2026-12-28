"""Unit tests for taxi_ml preprocessing, leakage guards, PSI, and baseline training."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from taxi_features.schema import ALL_FEATURE_COLUMNS
from taxi_ml.prepare import _parse_args as parse_prepare_args
from taxi_ml.preprocessing import (
    PROHIBITED_ML_FEATURES,
    apply_preprocessing_pandas,
    assert_no_feature_leakage,
    assign_distance_bucket,
    assign_temporal_split,
    classify_psi,
    compute_categorical_psi,
    compute_numeric_psi,
)
from taxi_ml.train import train_baselines


def _synthetic_gold_rows() -> pd.DataFrame:
    return pd.DataFrame(
        [
            # Valid metered train row (2015-01)
            {
                "trip_id": "t1",
                "pickup_datetime": datetime(2015, 1, 10, 8, 30),
                "duration_minutes": 18.0,
                "payment_type_key": 1,
                "rate_code_key": 1,
                "trip_distance_miles": 3.5,
                "pickup_latitude": 40.7580,
                "pickup_longitude": -73.9855,
                "dropoff_latitude": 40.7233,
                "dropoff_longitude": -74.0030,
                "fare_amount": 14.5,
                "vendor_name": "Creative Mobile Technologies",
                "rate_code_name": "Standard Rate",
            },
            # Voided payment (dropped Tier 1)
            {
                "trip_id": "t2",
                "pickup_datetime": datetime(2016, 1, 10, 12, 0),
                "duration_minutes": 10.0,
                "payment_type_key": 6,
                "rate_code_key": 1,
                "trip_distance_miles": 2.0,
                "pickup_latitude": 40.7580,
                "pickup_longitude": -73.9855,
                "dropoff_latitude": 40.7484,
                "dropoff_longitude": -73.9857,
                "fare_amount": 9.5,
                "vendor_name": "VeriFone Inc",
                "rate_code_name": "Standard Rate",
            },
            # Fare below NYC minimum $2.50 (dropped Tier 1)
            {
                "trip_id": "t3",
                "pickup_datetime": datetime(2016, 1, 11, 12, 0),
                "duration_minutes": 5.0,
                "payment_type_key": 2,
                "rate_code_key": 1,
                "trip_distance_miles": 0.5,
                "pickup_latitude": 40.7580,
                "pickup_longitude": -73.9855,
                "dropoff_latitude": 40.7614,
                "dropoff_longitude": -73.9776,
                "fare_amount": 1.5,
                "vendor_name": "VeriFone Inc",
                "rate_code_name": "Standard Rate",
            },
            # GPS glitch: distance < 0.85 * haversine (Tier 1 valid, Tier 2 ineligible)
            {
                "trip_id": "t4",
                "pickup_datetime": datetime(2016, 3, 5, 14, 0),
                "duration_minutes": 20.0,
                "payment_type_key": 1,
                "rate_code_key": 1,
                "trip_distance_miles": 1.0,
                "pickup_latitude": 40.7580,
                "pickup_longitude": -73.9855,
                "dropoff_latitude": 40.6413,
                "dropoff_longitude": -73.7781,
                "fare_amount": 52.0,
                "vendor_name": "VeriFone Inc",
                "rate_code_name": "Standard Rate",
            },
            # Extreme speed > 75 mph (kept Tier 1, ineligible Tier 2)
            {
                "trip_id": "t5",
                "pickup_datetime": datetime(2016, 3, 6, 10, 0),
                "duration_minutes": 1.0,
                "payment_type_key": 1,
                "rate_code_key": 1,
                "trip_distance_miles": 3.0,
                "pickup_latitude": 40.7580,
                "pickup_longitude": -73.9855,
                "dropoff_latitude": 40.7400,
                "dropoff_longitude": -73.9900,
                "fare_amount": 12.0,
                "vendor_name": "Creative Mobile Technologies",
                "rate_code_name": "Standard Rate",
            },
            # Negotiated Fare (preserved, is_metered_or_flat_rate == 0)
            {
                "trip_id": "t6",
                "pickup_datetime": datetime(2016, 2, 16, 18, 0),
                "duration_minutes": 25.0,
                "payment_type_key": 1,
                "rate_code_key": 5,
                "trip_distance_miles": 6.0,
                "pickup_latitude": 40.7580,
                "pickup_longitude": -73.9855,
                "dropoff_latitude": 40.7769,
                "dropoff_longitude": -73.8740,
                "fare_amount": 60.0,
                "vendor_name": "VeriFone Inc",
                "rate_code_name": "Negotiated Fare",
            },
        ]
    )


def test_tier1_and_tier2_preprocessing_rules() -> None:
    df = apply_preprocessing_pandas(_synthetic_gold_rows())
    # t2 (voided) and t3 (fare < 2.50) dropped in Tier 1
    assert set(df["trip_id"]) == {"t1", "t4", "t5", "t6"}

    by_id = df.set_index("trip_id")
    assert by_id.loc["t1", "is_clean_train_eligible"] == 1
    assert by_id.loc["t1", "is_metered_or_flat_rate"] == 1
    assert by_id.loc["t1", "split"] == "train"

    # t4 (GPS mismatch) and t5 (speed > 75) stay in test_full_valid, flagged ineligible
    assert by_id.loc["t4", "is_clean_train_eligible"] == 0
    assert by_id.loc["t4", "split"] == "test"
    assert by_id.loc["t5", "is_clean_train_eligible"] == 0
    assert by_id.loc["t5", "split"] == "test"

    # t6 (Negotiated Fare) preserved & marked non-metered
    assert by_id.loc["t6", "is_clean_train_eligible"] == 1
    assert by_id.loc["t6", "is_metered_or_flat_rate"] == 0
    assert by_id.loc["t6", "split"] == "val"


def test_temporal_split_boundaries() -> None:
    assert assign_temporal_split(datetime(2015, 1, 31, 23, 59)) == "train"
    assert assign_temporal_split(datetime(2016, 1, 1, 0, 0)) == "train"
    assert assign_temporal_split(datetime(2016, 2, 14, 23, 59)) == "train"
    assert assign_temporal_split(datetime(2016, 2, 15, 0, 0)) == "val"
    assert assign_temporal_split(datetime(2016, 2, 29, 23, 59)) == "val"
    assert assign_temporal_split(datetime(2016, 3, 1, 0, 0)) == "test"
    assert assign_temporal_split(datetime(2016, 3, 31, 23, 59)) == "test"
    with pytest.raises(ValueError, match="outside expected"):
        assign_temporal_split(datetime(2015, 7, 1, 12, 0))


def test_distance_buckets() -> None:
    assert assign_distance_bucket(0.5) == "lt_1mi"
    assert assign_distance_bucket(1.0) == "1_3mi"
    assert assign_distance_bucket(2.99) == "1_3mi"
    assert assign_distance_bucket(3.0) == "3_10mi"
    assert assign_distance_bucket(10.0) == "gt_10mi"


def test_assert_no_feature_leakage() -> None:
    assert_no_feature_leakage(list(ALL_FEATURE_COLUMNS))
    assert_no_feature_leakage(["trip_distance_miles", "weekday"], allow_subset=True)

    for leaked_col in (
        "duration_minutes",
        "total_amount",
        "tip_amount",
        "year",
        "month",
        "fare_per_mile",
    ):
        assert leaked_col in PROHIBITED_ML_FEATURES
        with pytest.raises(ValueError, match="leakage"):
            assert_no_feature_leakage(
                ["trip_distance_miles", leaked_col], allow_subset=True
            )


def test_psi_drift_metrics() -> None:
    assert compute_numeric_psi(
        [1, 2, 3, 4, 5], [1, 2, 3, 4, 5], bin_edges=[0, 2, 4, 6]
    ) == pytest.approx(0.0, abs=1e-9)
    shifted = compute_numeric_psi(
        [1, 1, 1, 2, 2, 3, 3, 4], [5, 5, 5, 5, 6, 6, 6, 6], bin_edges=[0, 2, 4, 7]
    )
    assert shifted >= 0.25
    assert classify_psi(0.02) == "stable"
    assert classify_psi(0.15) == "moderate_drift"
    assert classify_psi(shifted) == "significant_drift"

    cat_same = compute_categorical_psi({"A": 50, "B": 50}, {"A": 50, "B": 50})
    assert cat_same == pytest.approx(0.0, abs=1e-9)
    cat_shift = compute_categorical_psi({"A": 90, "B": 10}, {"A": 30, "B": 70})
    assert cat_shift >= 0.25


def test_train_baselines_end_to_end_on_local_parquet(tmp_path: Path) -> None:
    pytest.importorskip("pyarrow")
    rng = np.random.default_rng(42)

    def _make_split(n: int) -> pd.DataFrame:
        dist = rng.uniform(0.5, 15.0, size=n)
        rows = []
        for i, d in enumerate(dist):
            rows.append(
                {
                    "trip_id": f"id_{i}",
                    "pickup_datetime": datetime(2016, 1, 10, i % 24, 0),
                    "duration_minutes": max(2.0, d * 4.0),
                    "payment_type_key": 1,
                    "rate_code_key": 1 if i % 7 != 0 else 2,
                    "trip_distance_miles": float(d),
                    "pickup_latitude": 40.75 + float(rng.uniform(-0.03, 0.03)),
                    "pickup_longitude": -73.98 + float(rng.uniform(-0.03, 0.03)),
                    "dropoff_latitude": 40.75 + float(rng.uniform(-0.05, 0.05)),
                    "dropoff_longitude": -73.98 + float(rng.uniform(-0.05, 0.05)),
                    "fare_amount": float(
                        52.0 if i % 7 == 0 else 2.5 + 2.5 * d + rng.normal(0.0, 0.5)
                    ),
                    "vendor_name": "VeriFone Inc"
                    if i % 2 == 0
                    else "Creative Mobile Technologies",
                    "rate_code_name": "JFK" if i % 7 == 0 else "Standard Rate",
                }
            )
        return apply_preprocessing_pandas(pd.DataFrame(rows))

    dataset_dir = tmp_path / "dataset"
    for split_name, n_rows in (
        ("train", 120),
        ("val", 40),
        ("test_clean", 40),
        ("test_full_valid", 40),
    ):
        split_dir = dataset_dir / split_name
        split_dir.mkdir(parents=True, exist_ok=True)
        _make_split(n_rows).to_parquet(split_dir / "part-0.parquet", index=False)

    output_dir = tmp_path / "out"
    summary = train_baselines(dataset_dir=str(dataset_dir), output_dir=output_dir)
    assert (output_dir / "metrics.json").exists()
    assert summary["feature_count"] == len(ALL_FEATURE_COLUMNS)
    assert set(summary["models"].keys()) == {
        "heuristic_tariff",
        "ridge_log1p",
        "hgbr_baseline",
    }
    for model_metrics in summary["models"].values():
        assert {"val", "test_clean", "test_full_valid"} == set(model_metrics.keys())
        assert model_metrics["test_clean"]["rmse"] >= 0.0


def test_prepare_parse_args_handles_glue_style_flags() -> None:
    parsed = parse_prepare_args(
        [
            "--VAL_TARGET_ROWS",
            "500000",
            "--OUTPUT_DATASET_PREFIX",
            "s3://bucket/ds/",
            "--REPORT_PREFIX",
            "s3://bucket/rep/",
            "--extra-glue-flag",
            "ignored",
        ]
    )
    assert parsed["val_target_rows"] == 500000
    assert parsed["output_dataset_prefix"] == "s3://bucket/ds"
    assert parsed["report_prefix"] == "s3://bucket/rep"
