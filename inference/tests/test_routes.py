"""Unit tests for FastAPI inference routes with cached startup services."""

from __future__ import annotations

import pytest
from backend.api import routes as routes_module
from backend.app import app
from backend.services.feature_engineering_service import EngineeredFeatures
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


def test_health_endpoint_exposes_model_version() -> None:
    class FakePredictionService:
        model_version = "v1"
        model_source = "s3"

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

        def predict(self, features: EngineeredFeatures) -> float:
            nonlocal call_count
            call_count += 1
            return 42.346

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

        def predict(self, features: EngineeredFeatures) -> float:
            return 10.0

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


def test_prediction_service_loads_from_s3_registry_once(
    tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import shutil
    import sys
    import types

    import joblib
    from backend.config import Settings
    from backend.services.prediction_service import PredictionService

    dummy_model = tmp_path / "src_model.joblib"
    joblib.dump({"not_used": True}, dummy_model)
    dummy_manifest = tmp_path / "src_manifest.json"
    dummy_manifest.write_text(
        json.dumps(
            {
                "model_name": "nyc-taxi-fare-lgbm",
                "model_version": "v1",
                "feature_contract_version": "3.0.0",
            }
        ),
        encoding="utf-8",
    )

    downloads: list[str] = []

    class FakeS3:
        def download_file(self, bucket: str, key: str, dest: str) -> None:
            downloads.append(f"s3://{bucket}/{key}")
            src = dummy_manifest if key.endswith("manifest.json") else dummy_model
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
    assert svc.model_version == "v1"
    assert svc.model_source == "s3"
    assert downloads == [
        "s3://my-bucket/models/fare/v1/manifest.json",
        "s3://my-bucket/models/fare/v1/model.joblib",
    ]
