"""Unit tests for model registry publisher & self-contained serving payload."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pytest
from backend.config import Settings
from backend.services.prediction_service import PredictionService
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.preprocessing import OrdinalEncoder

from taxi_features import compute_trip_features
from taxi_features.schema import ALL_FEATURE_COLUMNS, CATEGORICAL_FEATURES
from taxi_ml.modeling import QuantileModelBundle
from taxi_ml.registry import (
    build_and_validate_manifest,
    export_quantile_serving_payload,
    export_serving_payload,
    publish_model_version,
    publish_quantiles_artifact,
)


def _fake_report() -> dict:
    return {
        "feature_contract_version": "3.0.0",
        "mart_iceberg_snapshot_id": "3648004426419066954",
        "mlflow_run_id": "86dee8c7035846e29a92789c00679247",
        "champion_model": "lgbm_log1p_l2",
        "models": {
            "lgbm_log1p_l2": {
                "test_clean": {"rmse": 1.8841, "mae": 1.0012, "r2": 0.9677}
            }
        },
    }


def test_build_and_validate_manifest_passes_contract_schema() -> None:
    manifest = build_and_validate_manifest(
        _fake_report(),
        model_name="nyc-taxi-fare-lgbm",
        model_version="v1",
        artifact_uri="s3://taxi-dev-lake-472125991652/models/fare/v1/model.joblib",
        scikit_learn_version="1.6.1",
        trained_at="2026-12-28T10:00:00Z",
    )
    assert manifest["model_version"] == "v1"
    assert manifest["feature_contract_version"] == "3.0.0"
    assert manifest["mlflow_run_id"] == "86dee8c7035846e29a92789c00679247"
    assert manifest["metrics"] == {"rmse": 1.8841, "mae": 1.0012, "r2": 0.9677}


def test_publish_and_serve_local_registry_payload(tmp_path: Path) -> None:
    cols = list(ALL_FEATURE_COLUMNS)
    num_cols = [c for c in cols if c not in CATEGORICAL_FEATURES]
    pre = ColumnTransformer(
        transformers=[
            ("num", "passthrough", num_cols),
            (
                "cat",
                OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1),
                list(CATEGORICAL_FEATURES),
            ),
        ]
    )
    feat = compute_trip_features(
        trip_distance_miles=3.5,
        pickup_latitude=40.7580,
        pickup_longitude=-73.9855,
        dropoff_latitude=40.7233,
        dropoff_longitude=-74.0030,
        vendor_name="VeriFone Inc",
        rate_code_name="Standard Rate",
        pickup_datetime=datetime(2016, 3, 7, 13, 0),
    )
    import pandas as pd

    x_sample = pre.fit_transform(pd.DataFrame([feat.to_dict()], columns=cols))
    dummy = DummyRegressor(strategy="constant", constant=float(np.log1p(15.0)))
    dummy.fit(x_sample, [float(np.log1p(15.0))])

    serving_dict = export_serving_payload(
        {
            "artifact_format": "taxi_fare_serving_v1",
            "feature_columns": cols,
            "preprocessor": pre,
            "model": dummy,
            "use_log1p": True,
            "smearing_factor": 1.0,
            "min_fare": 2.50,
        },
        model_name="nyc-taxi-fare-lgbm",
        model_version="v1",
    )

    bench_dir = tmp_path / "bench"
    bench_dir.mkdir()
    (bench_dir / "benchmark_report.json").write_text(
        json.dumps(_fake_report()), encoding="utf-8"
    )
    joblib.dump(serving_dict, bench_dir / "champion_model.joblib")

    reg_dir = tmp_path / "registry"
    manifest = publish_model_version(
        benchmark_dir=str(bench_dir),
        registry_uri=str(reg_dir),
        model_version="v1",
    )
    assert manifest["model_version"] == "v1"
    assert (reg_dir / "v1" / "model.joblib").exists()
    assert (reg_dir / "v1" / "manifest.json").exists()

    svc = PredictionService(
        Settings(
            model_path=reg_dir / "v1" / "model.joblib",
            model_version="v1",
        )
    )
    assert svc.model_version == "v1"
    assert svc.model_source == "local"
    pred = svc.predict(feat)
    assert pred == pytest.approx(15.0, abs=1e-4)


def _make_dummy_quantile_bundle(feat) -> tuple[QuantileModelBundle, list[str]]:
    import pandas as pd

    cols = list(ALL_FEATURE_COLUMNS)
    num_cols = [c for c in cols if c not in CATEGORICAL_FEATURES]
    pre = ColumnTransformer(
        transformers=[
            ("num", "passthrough", num_cols),
            (
                "cat",
                OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1),
                list(CATEGORICAL_FEATURES),
            ),
        ]
    )
    x_sample = pre.fit_transform(pd.DataFrame([feat.to_dict()], columns=cols))
    m10 = DummyRegressor(strategy="constant", constant=12.0).fit(x_sample, [12.0])
    m50 = DummyRegressor(strategy="constant", constant=15.0).fit(x_sample, [15.0])
    m90 = DummyRegressor(strategy="constant", constant=19.0).fit(x_sample, [19.0])
    bundle = QuantileModelBundle(
        feature_columns=cols,
        preprocessor=pre,
        model_p10=m10,
        model_p50=m50,
        model_p90=m90,
        q_hat=0.5,
        min_fare=2.50,
    )
    return bundle, cols


def test_export_quantile_serving_payload_has_zero_taxi_ml_refs() -> None:
    feat = compute_trip_features(
        trip_distance_miles=3.5,
        pickup_latitude=40.7580,
        pickup_longitude=-73.9855,
        dropoff_latitude=40.7233,
        dropoff_longitude=-74.0030,
        vendor_name="VeriFone Inc",
        rate_code_name="Standard Rate",
        pickup_datetime=datetime(2016, 3, 7, 13, 0),
    )
    bundle, cols = _make_dummy_quantile_bundle(feat)
    payload = export_quantile_serving_payload(
        bundle,
        model_name="nyc-taxi-fare-cqr",
        model_version="v1",
        confidence_level=0.80,
    )
    assert isinstance(payload, dict)
    assert payload["artifact_format"] == "taxi_quantile_serving_v1"
    assert payload["model_name"] == "nyc-taxi-fare-cqr"
    assert payload["model_version"] == "v1"
    assert payload["target_name"] == "fare_amount"
    assert payload["feature_contract_version"] == "3.0.0"
    assert payload["feature_columns"] == cols
    assert payload["q_hat"] == pytest.approx(0.5)
    assert payload["min_fare"] == pytest.approx(2.50)
    assert payload["confidence_level"] == pytest.approx(0.80)

    # Re-exporting an already-exported dict stays idempotent and updates metadata.
    reexported = export_quantile_serving_payload(
        payload,
        model_name="nyc-taxi-fare-cqr-v2",
        model_version="v2",
        confidence_level=0.90,
    )
    assert reexported["model_name"] == "nyc-taxi-fare-cqr-v2"
    assert reexported["model_version"] == "v2"
    assert reexported["confidence_level"] == pytest.approx(0.90)


def test_publish_quantiles_only_and_full_release_parity(tmp_path: Path) -> None:
    import pandas as pd

    feat = compute_trip_features(
        trip_distance_miles=3.5,
        pickup_latitude=40.7580,
        pickup_longitude=-73.9855,
        dropoff_latitude=40.7233,
        dropoff_longitude=-74.0030,
        vendor_name="VeriFone Inc",
        rate_code_name="Standard Rate",
        pickup_datetime=datetime(2016, 3, 7, 13, 0),
    )
    bundle, cols = _make_dummy_quantile_bundle(feat)
    bench_dir = tmp_path / "bench"
    bench_dir.mkdir()
    (bench_dir / "benchmark_report.json").write_text(
        json.dumps(_fake_report()), encoding="utf-8"
    )
    x_sample = bundle.preprocessor.transform(
        pd.DataFrame([feat.to_dict()], columns=cols)
    )
    dummy_fare = DummyRegressor(strategy="constant", constant=float(np.log1p(15.0)))
    dummy_fare.fit(x_sample, [float(np.log1p(15.0))])
    joblib.dump(
        export_serving_payload(
            {
                "artifact_format": "taxi_fare_serving_v1",
                "feature_columns": cols,
                "preprocessor": bundle.preprocessor,
                "model": dummy_fare,
                "use_log1p": True,
                "smearing_factor": 1.0,
                "min_fare": 2.50,
            },
            model_name="nyc-taxi-fare-lgbm",
            model_version="v1",
        ),
        bench_dir / "champion_model.joblib",
    )
    joblib.dump(bundle, bench_dir / "quantile_models.joblib")

    # 1. Full publish writes model.joblib, manifest.json, and quantiles.joblib.
    reg_dir = tmp_path / "registry"
    publish_model_version(
        benchmark_dir=str(bench_dir),
        registry_uri=str(reg_dir),
        model_version="v1",
        quantiles_filename="quantile_models.joblib",
    )
    assert (reg_dir / "v1" / "model.joblib").exists()
    assert (reg_dir / "v1" / "manifest.json").exists()
    assert (reg_dir / "v1" / "quantiles.joblib").exists()

    # 2. quantiles-only writes quantiles.joblib without creating manifest/model.
    reg_only = tmp_path / "registry_only"
    dest = publish_quantiles_artifact(
        benchmark_dir=str(bench_dir),
        registry_uri=str(reg_only),
        model_version="v1",
    )
    assert Path(dest).exists()
    assert not (reg_only / "v1" / "model.joblib").exists()
    assert not (reg_only / "v1" / "manifest.json").exists()

    # 3. PredictionService output matches QuantileModelBundle.predict_calibrated().
    lo_exp, _mid_exp, hi_exp = bundle.predict_calibrated(
        pd.DataFrame([feat.to_dict()], columns=cols)
    )
    svc = PredictionService(
        Settings(
            model_path=reg_dir / "v1" / "model.joblib",
            fare_quantiles_path=reg_dir / "v1" / "quantiles.joblib",
            model_version="v1",
        )
    )
    assert svc.fare_quantiles_loaded is True
    out = svc.predict_all(feat)
    assert out.predicted_fare == pytest.approx(15.0, abs=1e-4)
    assert out.fare_low == pytest.approx(float(lo_exp[0]), abs=1e-4)
    assert out.fare_high == pytest.approx(float(hi_exp[0]), abs=1e-4)
    assert out.confidence_level == pytest.approx(0.80)
