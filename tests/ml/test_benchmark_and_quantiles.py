"""Unit tests for Task 3 evaluation, CQR quantiles, sensitivity & full benchmark."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from taxi_ml.evaluation import (
    apply_cqr,
    calibrate_cqr,
    evaluate_distance_sensitivity,
    quantile_metrics,
    segment_evaluation,
)
from taxi_ml.preprocessing import apply_preprocessing_pandas
from taxi_ml.train import run_full_benchmark


def _make_synthetic_split(n: int, year: int, month: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dist = rng.uniform(0.5, 16.0, size=n)
    rows = []
    for i, d in enumerate(dist):
        is_jfk = i % 9 == 0
        is_neg = i % 11 == 0 and not is_jfk
        rate_key = 2 if is_jfk else (5 if is_neg else 1)
        rate_name = (
            "JFK" if is_jfk else ("Negotiated Fare" if is_neg else "Standard Rate")
        )
        fare = (
            52.0
            if is_jfk
            else (
                max(5.0, 4.0 + 3.0 * d + rng.normal(0.0, 1.5))
                if is_neg
                else max(2.5, 2.5 + 2.5 * d + rng.normal(0.0, 0.4))
            )
        )
        rows.append(
            {
                "trip_id": f"{year}{month}_{i}",
                "pickup_datetime": datetime(year, month, 1 + (i % 14), i % 24, 0),
                "duration_minutes": max(2.0, d * 4.0),
                "payment_type_key": 1,
                "rate_code_key": rate_key,
                "trip_distance_miles": float(d),
                "pickup_latitude": 40.75 + float(rng.uniform(-0.03, 0.03)),
                "pickup_longitude": -73.98 + float(rng.uniform(-0.03, 0.03)),
                "dropoff_latitude": 40.75 + float(rng.uniform(-0.05, 0.05)),
                "dropoff_longitude": -73.98 + float(rng.uniform(-0.05, 0.05)),
                "fare_amount": float(fare),
                "vendor_name": (
                    "VeriFone Inc" if i % 2 == 0 else "Creative Mobile Technologies"
                ),
                "rate_code_name": rate_name,
            }
        )
    return apply_preprocessing_pandas(pd.DataFrame(rows))


def test_cqr_calibration_achieves_target_coverage_and_non_crossing() -> None:
    rng = np.random.default_rng(7)
    y_val = rng.normal(15.0, 3.0, size=2000)
    q10_val = np.full_like(y_val, 14.0)  # intentionally too narrow
    q90_val = np.full_like(y_val, 16.0)

    q_hat = calibrate_cqr(y_val, q10_val, q90_val, alpha=0.20)
    assert q_hat > 0.0

    y_test = rng.normal(15.0, 3.0, size=2000)
    lo, mid, hi = apply_cqr(
        np.full_like(y_test, 14.0),
        np.full_like(y_test, 15.0),
        np.full_like(y_test, 16.0),
        q_hat,
        min_fare=2.50,
    )
    assert np.all(lo >= 2.50)
    assert np.all(lo <= mid)
    assert np.all(mid <= hi)

    qm = quantile_metrics(y_test, lo, mid, hi)
    assert 0.75 <= qm["coverage_80"] <= 0.85
    assert qm["crossing_rate"] == 0.0


def test_segment_evaluation_and_distance_sensitivity() -> None:
    df = _make_synthetic_split(120, 2016, 3, seed=1)
    y = df["fare_amount"].to_numpy(dtype=np.float64)
    preds = 2.5 + 2.5 * df["trip_distance_miles"].to_numpy(dtype=np.float64)

    seg = segment_evaluation(df, y, preds)
    assert seg["overall"]["n_rows"] == len(df)
    assert {"metered_or_flat_rate", "negotiated_fare"} == set(
        seg["metered_vs_negotiated"].keys()
    )
    assert "Standard Rate" in seg["by_rate_code"]
    assert {"rush_hour", "night", "off_peak_day"} == set(seg["by_time_regime"].keys())

    sens = evaluate_distance_sensitivity(
        lambda frame: 2.5 + 2.5 * frame["trip_distance_miles"].to_numpy(),
        df,
        y,
        deltas=(-0.10, 0.0, 0.10),
    )
    assert set(sens.keys()) == {"-10%", "+0%", "+10%"}
    assert sens["-10%"]["mae"] >= sens["+0%"]["mae"]


def test_run_full_benchmark_end_to_end(tmp_path: Path) -> None:
    pytest.importorskip("pyarrow")
    pytest.importorskip("lightgbm")
    pytest.importorskip("xgboost")

    dataset_dir = tmp_path / "ds"
    train_df = pd.concat(
        [
            _make_synthetic_split(120, 2015, 1, seed=10),
            _make_synthetic_split(120, 2016, 1, seed=11),
        ],
        ignore_index=True,
    )
    splits = {
        "train": train_df,
        "val": _make_synthetic_split(80, 2016, 2, seed=12),
        "test_clean": _make_synthetic_split(80, 2016, 3, seed=13),
        "test_full_valid": _make_synthetic_split(80, 2016, 3, seed=14),
    }
    for name, frame in splits.items():
        split_dir = dataset_dir / name
        split_dir.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(split_dir / "part-0.parquet", index=False)

    (dataset_dir / "_metadata.json").write_text(
        json.dumps({"mart_iceberg_snapshot_id": "1234567890"}), encoding="utf-8"
    )

    out_dir = tmp_path / "out"
    report = run_full_benchmark(
        dataset_dir=str(dataset_dir),
        output_dir=out_dir,
        n_estimators=15,
        ablation_estimators=10,
        ablation_max_rows=200,
    )
    assert (out_dir / "benchmark_report.json").exists()
    assert (out_dir / "champion_model.joblib").exists()
    assert (out_dir / "quantile_models.joblib").exists()
    assert report["mart_iceberg_snapshot_id"] == "1234567890"
    assert set(report["feature_group_ablation_val"].keys()) == {
        "core_10",
        "core_plus_temporal_16",
        "full_v3_31",
    }
    assert set(report["year_2015_weight_ablation_val"].keys()) == {
        "w_2015_1.0",
        "w_2015_0.5",
        "w_2015_0.0",
    }
    assert report["champion_model"] in {
        "huber_log1p",
        "lgbm_log1p_l2",
        "lgbm_huber",
        "xgb_hist_log1p",
    }
    assert report["quantile_cqr"]["test_clean_cqr"]["crossing_rate"] == 0.0
    assert len(report["permutation_importance_val"]) == 31
