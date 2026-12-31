"""Unit tests for Phase 7 ETA model and causal hourly demand forecasting."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from taxi_ml.demand import (
    build_demand_feature_splits,
    run_demand_benchmark,
    weekday_occurrences_in_month,
)
from taxi_ml.eta import heuristic_eta_minutes, run_eta_benchmark
from taxi_ml.preprocessing import apply_preprocessing_pandas, assert_no_feature_leakage


def _make_trip_split(n: int, *, month: int, day_start: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        d = float(rng.uniform(0.5, 14.0))
        hour = i % 24
        rush = 1 if hour in (7, 8, 9, 16, 17, 18, 19) else 0
        dur = max(1.5, d * (5.2 if rush else 3.6) + float(rng.normal(0.0, 0.8)))
        rows.append(
            {
                "trip_id": f"m{month}_d{day_start}_{i}",
                "pickup_datetime": datetime(2016, month, day_start + (i % 5), hour, 15),
                "duration_minutes": dur,
                "payment_type_key": 1,
                "rate_code_key": 1 if i % 10 != 0 else 2,
                "trip_distance_miles": d,
                "pickup_latitude": 40.75 + float(rng.uniform(-0.02, 0.02)),
                "pickup_longitude": -73.98 + float(rng.uniform(-0.02, 0.02)),
                "dropoff_latitude": 40.74 + float(rng.uniform(-0.04, 0.04)),
                "dropoff_longitude": -73.98 + float(rng.uniform(-0.04, 0.04)),
                "fare_amount": 52.0 if i % 10 == 0 else max(2.5, 2.5 + 2.5 * d),
                "vendor_name": "VeriFone Inc"
                if i % 2 == 0
                else "Creative Mobile Technologies",
                "rate_code_name": "JFK" if i % 10 == 0 else "Standard Rate",
            }
        )
    return apply_preprocessing_pandas(pd.DataFrame(rows))


def test_eta_target_preserved_without_feature_leakage() -> None:
    df = _make_trip_split(20, month=1, day_start=5, seed=1)
    assert "duration_minutes" in df.columns
    with pytest.raises(ValueError, match="leakage"):
        assert_no_feature_leakage(
            ["trip_distance_miles", "duration_minutes"], allow_subset=True
        )
    heur = heuristic_eta_minutes(df)
    assert len(heur) == len(df)
    assert np.all(heur >= 1.0)


def test_run_eta_benchmark_and_registry_publish(tmp_path: Path) -> None:
    pytest.importorskip("pyarrow")
    pytest.importorskip("lightgbm")
    pytest.importorskip("xgboost")

    ds = tmp_path / "ds"
    for name, month, day_start, n_rows, seed in (
        ("train", 1, 5, 160, 10),
        ("val", 2, 16, 60, 11),
        ("test_clean", 3, 2, 60, 12),
        ("test_full_valid", 3, 2, 60, 12),
    ):
        sdir = ds / name
        sdir.mkdir(parents=True, exist_ok=True)
        _make_trip_split(
            n_rows, month=month, day_start=day_start, seed=seed
        ).to_parquet(sdir / "part-0.parquet", index=False)

    out_dir = tmp_path / "eta_out"
    reg_dir = tmp_path / "eta_reg"
    report = run_eta_benchmark(
        dataset_dir=str(ds),
        output_dir=out_dir,
        n_estimators=25,
        registry_uri=str(reg_dir),
        model_version="v1",
    )

    assert (out_dir / "eta_report.json").exists()
    assert (out_dir / "eta_champion_model.joblib").exists()
    assert (out_dir / "eta_quantile_models.joblib").exists()
    assert (reg_dir / "v1" / "model.joblib").exists()
    assert (reg_dir / "v1" / "manifest.json").exists()
    assert set(report["models"].keys()) == {
        "heuristic_speed_eta",
        "lgbm_eta_log1p_l2",
        "lgbm_eta_huber",
        "xgb_eta_hist_log1p",
    }
    assert report["quantile_cqr"]["test_clean_cqr"]["crossing_rate"] == 0.0
    assert report["registry_manifest"]["model_name"] == "nyc-taxi-eta-lgbm"


def test_weekday_occurrences_in_month_leap_year_2016() -> None:
    # Feb 2016 had 29 days starting on Monday -> Mon=5, Tue=4.
    assert weekday_occurrences_in_month("2016-02", 1) == 5
    assert weekday_occurrences_in_month("2016-02", 2) == 4
    # Mar 2016 had 31 days starting on Tuesday -> Tue=5, Wed=5, Thu=5, Mon=4.
    assert weekday_occurrences_in_month("2016-03", 1) == 4
    assert weekday_occurrences_in_month("2016-03", 2) == 5
    assert weekday_occurrences_in_month("2016-03", 4) == 5


def _synthetic_hourly_demand(test_multiplier: float = 1.0) -> pd.DataFrame:
    rows = []
    months = ("2015-01", "2016-01", "2016-02", "2016-03")
    for ym in months:
        mult = test_multiplier if ym == "2016-03" else 1.0
        for loc_key, lat, lon, base in (
            (101, 40.758, -73.985, 80),
            (102, 40.723, -74.003, 30),
            (103, 40.641, -73.778, 12),
        ):
            for dow in (1, 3, 6):
                for hour in (2, 8, 12, 18):
                    rush = (dow <= 5) and (hour in (8, 18))
                    bucket = (
                        "Night"
                        if hour == 2
                        else "Morning"
                        if hour == 8
                        else "Afternoon"
                        if hour == 12
                        else "Evening"
                    )
                    cnt = int(base * (1.5 if rush else 0.8) * 4 * mult)
                    rows.append(
                        {
                            "year_month": ym,
                            "pickup_day_of_week": dow,
                            "pickup_day_name": "Mon",
                            "is_weekend": dow >= 6,
                            "pickup_hour": hour,
                            "time_of_day_bucket": bucket,
                            "is_rush_hour": rush,
                            "pickup_location_key": loc_key,
                            "pickup_grid_lat": lat,
                            "pickup_grid_lon": lon,
                            "trip_count": cnt,
                        }
                    )
    return pd.DataFrame(rows)


def test_demand_causal_lags_have_zero_future_leakage() -> None:
    tr1, va1, te1 = build_demand_feature_splits(
        _synthetic_hourly_demand(test_multiplier=1.0)
    )
    tr2, va2, te2 = build_demand_feature_splits(
        _synthetic_hourly_demand(test_multiplier=10.0)
    )

    pd.testing.assert_frame_equal(tr1, tr2)
    pd.testing.assert_frame_equal(va1, va2)
    # Historical lag features on test (2016-03) must NOT depend on 2016-03 target!
    for col in (
        "hist_slot_demand",
        "hist_cell_hour_demand",
        "hist_cell_dow_demand",
        "hist_cell_mean_demand",
    ):
        np.testing.assert_allclose(te1[col].to_numpy(), te2[col].to_numpy())


def test_run_demand_benchmark_end_to_end(tmp_path: Path) -> None:
    pytest.importorskip("pyarrow")
    pytest.importorskip("lightgbm")
    pytest.importorskip("xgboost")

    hd_dir = tmp_path / "hourly_demand"
    hd_dir.mkdir(parents=True)
    _synthetic_hourly_demand().to_parquet(hd_dir / "part-0.parquet", index=False)

    out_dir = tmp_path / "demand_out"
    report = run_demand_benchmark(
        hourly_demand_dir=str(hd_dir),
        output_dir=out_dir,
        n_estimators=25,
    )
    assert (out_dir / "demand_report.json").exists()
    assert (out_dir / "demand_champion_model.joblib").exists()
    assert set(report["models"].keys()) == {
        "seasonal_persistence_baseline",
        "lgbm_demand_poisson",
        "lgbm_demand_log1p_l2",
        "xgb_demand_poisson",
    }
    assert report["champion_model"] in report["models"]
