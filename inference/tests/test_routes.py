"""Unit tests for FastAPI inference routes with cached startup services."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from backend.api import routes as routes_module
from backend.app import app
from backend.services.feature_engineering_service import EngineeredFeatures
from backend.services.prediction_service import PredictionOutput
from backend.services.routing_service import RouteResult
from fastapi.testclient import TestClient

client = TestClient(app)


def _valid_request_body() -> dict[str, object]:
    return {
        "pickup_latitude": 40.7580,
        "pickup_longitude": -73.9855,
        "dropoff_latitude": 40.6413,
        "dropoff_longitude": -73.7781,
        "vendor_name": "Creative Mobile Technologies",
        "rate_code_name": "Standard Rate",
    }


class _IdentityTransformer:
    def transform(self, df):  # type: ignore[no-untyped-def]
        return [[0.0] * len(df.columns)]


class _ConstModel:
    def __init__(self, value: float) -> None:
        self._value = value

    def predict(self, x):  # type: ignore[no-untyped-def]
        return [self._value]


def _make_dummy_quantiles_dict(
    *,
    q10: float = 12.0,
    q90: float = 18.0,
    q_hat: float = 0.5,
    min_fare: float = 2.50,
    confidence_level: float = 0.80,
    contract_version: str = "3.0.0",
) -> dict[str, object]:
    from taxi_features.schema import ALL_FEATURE_COLUMNS

    return {
        "artifact_format": "taxi_quantile_serving_v1",
        "model_name": "nyc-taxi-fare-cqr",
        "model_version": "v1",
        "target_name": "fare_amount",
        "feature_contract_version": contract_version,
        "feature_columns": list(ALL_FEATURE_COLUMNS),
        "preprocessor": _IdentityTransformer(),
        "model_p10": _ConstModel(q10),
        "model_p50": _ConstModel((q10 + q90) / 2.0),
        "model_p90": _ConstModel(q90),
        "q_hat": q_hat,
        "min_fare": min_fare,
        "confidence_level": confidence_level,
    }


def _make_dummy_point_dict(
    *,
    raw_value: float = 15.0,
    min_fare: float = 2.50,
    use_log1p: bool = False,
    smearing_factor: float = 1.0,
) -> dict[str, object]:
    from taxi_features.schema import ALL_FEATURE_COLUMNS

    return {
        "artifact_format": "taxi_fare_serving_v1",
        "feature_columns": list(ALL_FEATURE_COLUMNS),
        "preprocessor": _IdentityTransformer(),
        "model": _ConstModel(raw_value),
        "use_log1p": use_log1p,
        "smearing_factor": smearing_factor,
        "min_fare": min_fare,
    }


def test_health_endpoint_exposes_model_version() -> None:
    class FakePredictionService:
        model_version = "v1"
        model_source = "s3"
        eta_model_version = "v1"
        eta_model_source = "s3"
        fare_quantiles_loaded = True

    app.dependency_overrides[routes_module.get_prediction_service] = lambda: (
        FakePredictionService()
    )
    try:
        response = client.get("/api/v1/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "model_version": "v1",
        "model_source": "s3",
        "eta_model_version": "v1",
        "eta_model_source": "s3",
        "fare_quantiles_loaded": True,
    }


def test_health_endpoint_defaults_for_degraded_service() -> None:
    class MinimalPredictionService:
        model_version = "unloaded"
        model_source = "none"

    app.dependency_overrides[routes_module.get_prediction_service] = lambda: (
        MinimalPredictionService()
    )
    try:
        response = client.get("/api/v1/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "model_version": "unloaded",
        "model_source": "none",
        "eta_model_version": "unloaded",
        "eta_model_source": "none",
        "fare_quantiles_loaded": False,
    }


def test_predict_happy_path_and_reuses_cached_service() -> None:
    call_count = 0

    class FakeRoutingService:
        async def get_route(
            self,
            pickup_latitude: float,
            pickup_longitude: float,
            dropoff_latitude: float,
            dropoff_longitude: float,
        ) -> RouteResult:
            return RouteResult(
                distance_meters=3218.688,
                geometry=[[-73.9855, 40.7580], [-73.7781, 40.6413]],
            )

    class FakePredictionService:
        model_version = "v1"
        model_source = "s3"

        def predict_all(self, features: EngineeredFeatures) -> PredictionOutput:
            nonlocal call_count
            call_count += 1
            return PredictionOutput(
                predicted_fare=42.346,
                fare_low=38.124,
                fare_high=47.896,
                confidence_level=0.80,
                predicted_duration_minutes=34.56,
            )

    fake_routing = FakeRoutingService()
    fake_prediction = FakePredictionService()
    app.dependency_overrides[routes_module.get_routing_service] = lambda: fake_routing
    app.dependency_overrides[routes_module.get_prediction_service] = lambda: (
        fake_prediction
    )
    try:
        r1 = client.post("/api/v1/predict", json=_valid_request_body())
        r2 = client.post("/api/v1/predict", json=_valid_request_body())
    finally:
        app.dependency_overrides.clear()

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert call_count == 2
    assert r1.json() == {
        "predicted_fare": 42.35,
        "fare_low": 38.12,
        "fare_high": 47.9,
        "confidence_level": 0.8,
        "predicted_duration_minutes": 34.6,
        "trip_distance_miles": 2.0,
        "currency": "USD",
        "route_geometry": [[-73.9855, 40.7580], [-73.7781, 40.6413]],
    }


def test_predict_graceful_degradation_when_eta_and_cqr_missing() -> None:
    captured_times: list[datetime | None] = []

    class FakeRoutingService:
        async def get_route(
            self,
            pickup_latitude: float,
            pickup_longitude: float,
            dropoff_latitude: float,
            dropoff_longitude: float,
        ) -> RouteResult:
            return RouteResult(
                distance_meters=3218.688,
                geometry=[[-73.9855, 40.7580], [-73.7781, 40.6413]],
            )

    class SpyFeatureService:
        def build_features(self, *args, current_time: datetime | None = None):  # type: ignore[no-untyped-def]
            from backend.services.feature_engineering_service import (
                FeatureEngineeringService,
            )

            captured_times.append(current_time)
            return FeatureEngineeringService().build_features(
                *args, current_time=current_time
            )

    class FareOnlyPredictionService:
        def predict(self, features: EngineeredFeatures) -> float:
            return 19.874

    app.dependency_overrides[routes_module.get_routing_service] = lambda: (
        FakeRoutingService()
    )
    app.dependency_overrides[routes_module.get_feature_service] = lambda: (
        SpyFeatureService()
    )
    app.dependency_overrides[routes_module.get_prediction_service] = lambda: (
        FareOnlyPredictionService()
    )
    try:
        body = _valid_request_body()
        body["pickup_datetime"] = "2016-03-07T17:30:00"
        response = client.post("/api/v1/predict", json=body)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert captured_times == [datetime(2016, 3, 7, 17, 30, 0)]
    assert response.json() == {
        "predicted_fare": 19.87,
        "fare_low": None,
        "fare_high": None,
        "confidence_level": None,
        "predicted_duration_minutes": None,
        "trip_distance_miles": 2.0,
        "currency": "USD",
        "route_geometry": [[-73.9855, 40.7580], [-73.7781, 40.6413]],
    }


def test_predict_validation_error_returns_422() -> None:
    payload = _valid_request_body()
    payload["pickup_latitude"] = 95.0
    response = client.post("/api/v1/predict", json=payload)
    assert response.status_code == 422


def test_predict_downstream_error_returns_400() -> None:
    class FailingRoutingService:
        async def get_route(
            self,
            pickup_latitude: float,
            pickup_longitude: float,
            dropoff_latitude: float,
            dropoff_longitude: float,
        ) -> RouteResult:
            raise ValueError("OSRM unavailable")

    class FakePredictionService:
        model_version = "v1"
        model_source = "local"

        def predict_all(self, features: EngineeredFeatures) -> PredictionOutput:
            return PredictionOutput(predicted_fare=10.0)

    app.dependency_overrides[routes_module.get_routing_service] = lambda: (
        FailingRoutingService()
    )
    app.dependency_overrides[routes_module.get_prediction_service] = lambda: (
        FakePredictionService()
    )
    try:
        response = client.post("/api/v1/predict", json=_valid_request_body())
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400
    assert response.json() == {"detail": "OSRM unavailable"}


def test_prediction_service_loads_fare_cqr_and_eta_from_s3_with_separate_caches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import shutil
    import sys
    import types

    import joblib
    from backend.config import Settings
    from backend.services.prediction_service import PredictionService

    fare_model = tmp_path / "src_fare_model.joblib"
    joblib.dump({"not_used": True}, fare_model)
    eta_model = tmp_path / "src_eta_model.joblib"
    joblib.dump({"eta_not_used": True}, eta_model)
    fare_quantiles = tmp_path / "src_fare_quantiles.joblib"
    joblib.dump(_make_dummy_quantiles_dict(), fare_quantiles)

    fare_manifest = tmp_path / "src_fare_manifest.json"
    fare_manifest.write_text(
        json.dumps(
            {
                "model_name": "nyc-taxi-fare-lgbm",
                "model_version": "v1",
                "feature_contract_version": "3.0.0",
            }
        ),
        encoding="utf-8",
    )
    eta_manifest = tmp_path / "src_eta_manifest.json"
    eta_manifest.write_text(
        json.dumps(
            {
                "model_name": "nyc-taxi-eta-xgb",
                "model_version": "v1",
                "feature_contract_version": "3.0.0",
            }
        ),
        encoding="utf-8",
    )

    downloads: list[tuple[str, str]] = []
    file_map = {
        "models/fare/v1/manifest.json": fare_manifest,
        "models/fare/v1/model.joblib": fare_model,
        "models/fare/v1/quantiles.joblib": fare_quantiles,
        "models/eta/v1/manifest.json": eta_manifest,
        "models/eta/v1/model.joblib": eta_model,
    }

    class FakeS3:
        def download_file(self, bucket: str, key: str, dest: str) -> None:
            downloads.append((f"s3://{bucket}/{key}", dest))
            shutil.copyfile(file_map[key], dest)

    fake_boto3 = types.SimpleNamespace(client=lambda service, **kwargs: FakeS3())
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)

    cache_root = tmp_path / "cache"
    svc = PredictionService(
        Settings(
            model_registry_s3_uri="s3://my-bucket/models/fare",
            model_version="v1",
            eta_model_registry_s3_uri="s3://my-bucket/models/eta",
            eta_model_version="v1",
            model_cache_dir=cache_root,
        )
    )
    assert svc.model_version == "v1"
    assert svc.model_source == "s3"
    assert svc.eta_model_version == "v1"
    assert svc.eta_model_source == "s3"
    assert svc.fare_quantiles_loaded is True
    assert [u for u, _ in downloads] == [
        "s3://my-bucket/models/fare/v1/manifest.json",
        "s3://my-bucket/models/fare/v1/model.joblib",
        "s3://my-bucket/models/fare/v1/quantiles.joblib",
        "s3://my-bucket/models/eta/v1/manifest.json",
        "s3://my-bucket/models/eta/v1/model.joblib",
    ]
    assert (cache_root / "v1" / "model.joblib").exists()
    assert (cache_root / "v1" / "quantiles.joblib").exists()
    assert (cache_root / "eta" / "v1" / "model.joblib").exists()


def test_prediction_service_handles_missing_s3_quantiles_gracefully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import shutil
    import sys
    import types

    import joblib
    from backend.config import Settings
    from backend.services.prediction_service import PredictionService

    fare_model = tmp_path / "src_fare_model.joblib"
    joblib.dump(_make_dummy_point_dict(raw_value=14.5), fare_model)
    fare_manifest = tmp_path / "src_fare_manifest.json"
    fare_manifest.write_text(
        json.dumps(
            {
                "model_name": "nyc-taxi-fare-lgbm",
                "model_version": "v1",
                "feature_contract_version": "3.0.0",
            }
        ),
        encoding="utf-8",
    )

    class _MissingKeyError(Exception):
        def __init__(self, message: str) -> None:
            super().__init__(message)
            self.response = {"Error": {"Code": "NoSuchKey"}}

    class FakeS3:
        def download_file(self, bucket: str, key: str, dest: str) -> None:
            if key.endswith("quantiles.joblib"):
                raise _MissingKeyError("Not Found")
            src = fare_manifest if key.endswith("manifest.json") else fare_model
            shutil.copyfile(src, dest)

    fake_boto3 = types.SimpleNamespace(client=lambda service, **kwargs: FakeS3())
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)

    svc = PredictionService(
        Settings(
            model_registry_s3_uri="s3://my-bucket/models/fare",
            model_version="v1",
            model_cache_dir=tmp_path / "cache",
        )
    )
    assert svc.model_source == "s3"
    assert svc.fare_quantiles_loaded is False
    assert svc.eta_model_source == "none"


def test_prediction_service_rejects_eta_and_quantiles_contract_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import shutil
    import sys
    import types

    import joblib
    from backend.config import Settings
    from backend.services.prediction_service import PredictionService

    bad_quantiles = tmp_path / "bad_quantiles.joblib"
    joblib.dump(_make_dummy_quantiles_dict(contract_version="2.0.0"), bad_quantiles)
    fare_model = tmp_path / "fare_model.joblib"
    joblib.dump(_make_dummy_point_dict(raw_value=14.5), fare_model)

    with pytest.raises(ValueError, match="Quantiles contract version mismatch"):
        PredictionService(
            Settings(
                model_path=fare_model,
                fare_quantiles_path=bad_quantiles,
            )
        )

    bad_eta_manifest = tmp_path / "bad_eta_manifest.json"
    bad_eta_manifest.write_text(
        json.dumps(
            {
                "model_name": "nyc-taxi-eta-xgb",
                "model_version": "v1",
                "feature_contract_version": "2.0.0",
            }
        ),
        encoding="utf-8",
    )

    class FakeS3:
        def download_file(self, bucket: str, key: str, dest: str) -> None:
            src = bad_eta_manifest if key.endswith("manifest.json") else fare_model
            shutil.copyfile(src, dest)

    fake_boto3 = types.SimpleNamespace(client=lambda service, **kwargs: FakeS3())
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)

    with pytest.raises(ValueError, match="Model contract version mismatch"):
        PredictionService(
            Settings(
                model_path=fare_model,
                enable_fare_quantiles=False,
                eta_model_registry_s3_uri="s3://my-bucket/models/eta",
                eta_model_version="v1",
                model_cache_dir=tmp_path / "cache",
            )
        )


def test_prediction_service_cqr_clamping_crossing_and_unloaded_edges(
    tmp_path: Path,
) -> None:
    import joblib
    from backend.config import Settings
    from backend.services.prediction_service import PredictionService

    from taxi_features import compute_trip_features

    feat = compute_trip_features(
        trip_distance_miles=1.2,
        pickup_latitude=40.7580,
        pickup_longitude=-73.9855,
        dropoff_latitude=40.7484,
        dropoff_longitude=-73.9857,
        vendor_name="VeriFone Inc",
        rate_code_name="Standard Rate",
        pickup_datetime=datetime(2016, 3, 7, 13, 0),
    )

    # Crossing + below-floor quantiles get clamped: min_fare <= fare_low <= fare_high.
    fare_path = tmp_path / "fare.joblib"
    eta_path = tmp_path / "eta.joblib"
    q_path = tmp_path / "quantiles.joblib"
    joblib.dump(_make_dummy_point_dict(raw_value=1.0, min_fare=2.50), fare_path)
    joblib.dump(_make_dummy_point_dict(raw_value=0.1, min_fare=0.50), eta_path)
    joblib.dump(
        _make_dummy_quantiles_dict(q10=2.0, q90=1.0, q_hat=0.8, min_fare=2.50),
        q_path,
    )

    svc = PredictionService(
        Settings(
            model_path=fare_path,
            fare_quantiles_path=q_path,
            eta_model_path=eta_path,
            model_version="v1",
            eta_model_version="v1",
        )
    )
    out = svc.predict_all(feat)
    assert out.predicted_fare == pytest.approx(2.50)
    assert out.fare_low == pytest.approx(2.50)
    assert out.fare_high == pytest.approx(2.50)
    assert out.confidence_level == pytest.approx(0.80)
    assert out.predicted_duration_minutes == pytest.approx(0.50)

    # Unloaded service raises RuntimeError on predict_all.
    unloaded = PredictionService(
        Settings(
            model_path=tmp_path / "missing_fare.joblib",
            fallback_model_path=tmp_path / "missing_fallback.joblib",
            eta_model_path=tmp_path / "missing_eta.joblib",
            fare_quantiles_path=tmp_path / "missing_q.joblib",
        ),
        allow_missing=True,
    )
    assert unloaded.model_source == "none"
    assert unloaded.eta_model_source == "none"
    assert unloaded.fare_quantiles_loaded is False
    with pytest.raises(RuntimeError, match="No fare prediction model is loaded"):
        unloaded.predict_all(feat)
