"""Unit tests for fare anomaly scoring and monthly PSI drift parity helpers."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from scripts.run_monthly_psi_drift import (
    compute_monthly_psi_matrix_pandas,
    render_psi_sql,
)
from taxi_features.schema import ALL_FEATURE_COLUMNS
from taxi_ml.anomaly import ANOMALY_OUTPUT_COLUMNS, run_fare_anomaly_scoring
from taxi_ml.preprocessing import apply_preprocessing_pandas


class _LinearFareStub:
    def predict(self, x_mat: np.ndarray) -> np.ndarray:
        # Column 0 is trip_distance_miles in ALL_FEATURE_COLUMNS.
        return 2.5 + 2.5 * x_mat[:, 0]


class _IdentityTransformer:
    def transform(self, df: pd.DataFrame) -> np.ndarray:
        return df[["trip_distance_miles"]].to_numpy(dtype=np.float32)


def _synthetic_trips(
    month: int, day_start: int, *, inject_anomaly: bool
) -> pd.DataFrame:
    rng = np.random.default_rng(100 + month)
    rows = []
    for i in range(80):
        d = float(rng.uniform(1.0, 10.0))
        fare = 2.5 + 2.5 * d + float(rng.normal(0.0, 0.3))
        if inject_anomaly and i == 0:
            fare = 120.0  # extreme overcharge
        if inject_anomaly and i == 1:
            fare = 2.5  # extreme undercharge for long trip
            d = 15.0
        rows.append(
            {
                "trip_id": f"m{month}_{i}",
                "pickup_datetime": datetime(2016, month, day_start + (i % 5), 10, 0),
                "duration_minutes": max(2.0, d * 3.5),
                "payment_type_key": 1,
                "rate_code_key": 1,
                "trip_distance_miles": d,
                "pickup_latitude": 40.75,
                "pickup_longitude": -73.98,
                "dropoff_latitude": 40.73,
                "dropoff_longitude": -73.99,
                "fare_amount": max(2.5, fare),
                "vendor_name": "VeriFone Inc",
                "rate_code_name": "Standard Rate",
            }
        )
    return apply_preprocessing_pandas(pd.DataFrame(rows))


def test_run_fare_anomaly_scoring_flags_injected_outliers(tmp_path: Path) -> None:
    pytest.importorskip("pyarrow")
    ds = tmp_path / "ds"
    for name, month, day_start, inject in (
        ("train", 1, 5, False),
        ("val", 2, 16, False),
        ("test_full_valid", 3, 2, True),
    ):
        sdir = ds / name
        sdir.mkdir(parents=True, exist_ok=True)
        _synthetic_trips(month, day_start, inject_anomaly=inject).to_parquet(
            sdir / "part-0.parquet", index=False
        )

    # Pickle-friendly self-contained serving payload matching S3 registry format.
    model_path = tmp_path / "model.joblib"
    payload = {
        "artifact_format": "taxi_fare_serving_v1",
        "model_name": "stub-fare",
        "model_version": "v1",
        "feature_columns": list(ALL_FEATURE_COLUMNS),
        "preprocessor": _IdentityTransformer(),
        "model": _LinearFareStub(),
        "use_log1p": False,
        "smearing_factor": 1.0,
        "min_fare": 2.5,
    }
    joblib.dump(payload, model_path)

    staging = tmp_path / "staging" / "anomalies.parquet"
    out_dir = tmp_path / "out"
    report = run_fare_anomaly_scoring(
        dataset_dir=str(ds),
        fare_model_uri=str(model_path),
        output_dir=out_dir,
        staging_parquet_uri=str(staging),
        contamination=0.05,
        zscore_threshold=3.5,
        min_abs_residual=5.0,
    )

    assert staging.exists()
    assert (out_dir / "anomaly_report.json").exists()
    flagged = pd.read_parquet(staging)
    assert list(flagged.columns) == list(ANOMALY_OUTPUT_COLUMNS)
    assert "m3_0" in set(flagged["trip_id"])
    assert "m3_1" in set(flagged["trip_id"])
    assert report["total_flagged"] == len(flagged)


def test_monthly_psi_matrix_pandas_detects_drift() -> None:
    m1 = _synthetic_trips(1, 5, inject_anomaly=False)
    m2 = _synthetic_trips(2, 5, inject_anomaly=False)
    m3 = _synthetic_trips(3, 5, inject_anomaly=False)
    m3["fare_amount"] = m3["fare_amount"] * 3.0
    m3["vendor_name"] = "Creative Mobile Technologies"

    combined = pd.concat([m1, m2, m3], ignore_index=True)
    rows = compute_monthly_psi_matrix_pandas(combined, baseline_month="2016-01")

    by_key = {(r["year_month"], r["feature_name"]): r for r in rows}
    # Baseline vs itself is 0.0 (stable)
    assert by_key[("2016-01", "fare_amount")]["psi_value"] == pytest.approx(
        0.0, abs=1e-6
    )
    assert by_key[("2016-01", "fare_amount")]["drift_status"] == "stable"
    # Shifted month shows significant drift on fare_amount & vendor_name
    assert by_key[("2016-03", "fare_amount")]["drift_status"] == "significant_drift"
    assert by_key[("2016-03", "vendor_name")]["drift_status"] == "significant_drift"


def test_render_psi_sql_validates_inputs() -> None:
    rendered = render_psi_sql("taxi_gold", "2016-01")
    assert "${" not in rendered
    assert "taxi_gold.mart_ml_trip_features" in rendered
    assert "2016-01" in rendered

    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        render_psi_sql("taxi_gold; DROP TABLE x", "2016-01")
    with pytest.raises(ValueError, match="Invalid batch month"):
        render_psi_sql("taxi_gold", "2016-13")
