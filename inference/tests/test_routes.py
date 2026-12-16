"""Unit tests for FastAPI inference routes."""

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


def test_health_endpoint_returns_ok() -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_predict_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeRoutingService:
        def __init__(self, settings: object) -> None:
            self._settings = settings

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
        def __init__(self, settings: object) -> None:
            self._settings = settings

        def predict(self, features: EngineeredFeatures) -> float:
            return 42.346

    monkeypatch.setattr(routes_module, "RoutingService", FakeRoutingService)
    monkeypatch.setattr(routes_module, "PredictionService", FakePredictionService)

    response = client.post("/api/v1/predict", json=_valid_request_body())
    assert response.status_code == 200
    assert response.json() == {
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


def test_predict_downstream_error_returns_400(monkeypatch: pytest.MonkeyPatch) -> None:
    class FailingRoutingService:
        def __init__(self, settings: object) -> None:
            self._settings = settings

        async def get_route(
            self,
            pickup_latitude: float,
            pickup_longitude: float,
            dropoff_latitude: float,
            dropoff_longitude: float,
        ) -> RouteResult:
            raise ValueError("OSRM unavailable")

    class FakePredictionService:
        def __init__(self, settings: object) -> None:
            self._settings = settings

        def predict(self, features: EngineeredFeatures) -> float:
            return 10.0

    monkeypatch.setattr(routes_module, "RoutingService", FailingRoutingService)
    monkeypatch.setattr(routes_module, "PredictionService", FakePredictionService)

    response = client.post("/api/v1/predict", json=_valid_request_body())
    assert response.status_code == 400
    assert response.json() == {"detail": "OSRM unavailable"}
