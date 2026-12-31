"""Unit tests for request and response Pydantic schemas."""

from __future__ import annotations

from datetime import datetime

import pytest
from backend.schemas.predict import HealthResponse, PredictRequest, PredictResponse
from pydantic import ValidationError


def _valid_payload() -> dict[str, object]:
    return {
        "pickup_latitude": 40.7580,
        "pickup_longitude": -73.9855,
        "dropoff_latitude": 40.6413,
        "dropoff_longitude": -73.7781,
        "vendor_name": "Creative Mobile Technologies",
        "rate_code_name": "Standard Rate",
    }


def test_predict_request_accepts_valid_payload() -> None:
    req = PredictRequest(**_valid_payload())
    assert req.pickup_latitude == 40.7580
    assert req.vendor_name == "Creative Mobile Technologies"


def test_predict_request_accepts_coordinate_boundaries() -> None:
    req = PredictRequest(
        pickup_latitude=-90.0,
        pickup_longitude=-180.0,
        dropoff_latitude=90.0,
        dropoff_longitude=180.0,
        vendor_name="V",
        rate_code_name="R",
    )
    assert req.pickup_latitude == -90.0
    assert req.dropoff_longitude == 180.0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("pickup_latitude", -90.1),
        ("pickup_latitude", 90.1),
        ("dropoff_latitude", -90.1),
        ("dropoff_latitude", 90.1),
        ("pickup_longitude", -180.1),
        ("pickup_longitude", 180.1),
        ("dropoff_longitude", -180.1),
        ("dropoff_longitude", 180.1),
        ("vendor_name", ""),
        ("rate_code_name", ""),
    ],
)
def test_predict_request_rejects_invalid_fields(field: str, value: object) -> None:
    payload = _valid_payload()
    payload[field] = value
    with pytest.raises(ValidationError):
        PredictRequest(**payload)


def test_predict_response_defaults_currency_to_usd() -> None:
    resp = PredictResponse(
        predicted_fare=24.5,
        trip_distance_miles=5.2,
        route_geometry=[[-73.9855, 40.7580], [-73.9772, 40.7527]],
    )
    assert resp.currency == "USD"
    assert resp.predicted_fare == 24.5
    assert resp.trip_distance_miles == 5.2
    assert resp.fare_low is None
    assert resp.fare_high is None
    assert resp.confidence_level is None
    assert resp.predicted_duration_minutes is None
    assert len(resp.route_geometry) == 2


def test_predict_request_accepts_optional_pickup_datetime() -> None:
    req_default = PredictRequest(**_valid_payload())
    assert req_default.pickup_datetime is None

    naive = PredictRequest(**_valid_payload(), pickup_datetime="2016-03-07T17:30:00")
    assert naive.pickup_datetime == datetime(2016, 3, 7, 17, 30, 0)

    aware = PredictRequest(
        **_valid_payload(), pickup_datetime="2016-03-07T22:30:00+00:00"
    )
    assert aware.pickup_datetime is not None
    assert aware.pickup_datetime.tzinfo is not None

    with pytest.raises(ValidationError):
        PredictRequest(**_valid_payload(), pickup_datetime="not-a-timestamp")


def test_predict_response_accepts_cqr_and_eta_and_validates_bounds() -> None:
    resp = PredictResponse(
        predicted_fare=15.67,
        fare_low=13.66,
        fare_high=18.24,
        confidence_level=0.8,
        predicted_duration_minutes=20.8,
        trip_distance_miles=3.5,
        route_geometry=[[-73.9855, 40.7580], [-74.0030, 40.7233]],
    )
    assert resp.fare_low == 13.66
    assert resp.fare_high == 18.24
    assert resp.confidence_level == 0.8
    assert resp.predicted_duration_minutes == 20.8

    for bad_kwargs in (
        {"fare_low": -0.1},
        {"fare_high": -1.0},
        {"confidence_level": 1.1},
        {"confidence_level": -0.1},
        {"predicted_duration_minutes": -2.0},
    ):
        with pytest.raises(ValidationError):
            PredictResponse(
                predicted_fare=10.0,
                trip_distance_miles=2.0,
                route_geometry=[],
                **bad_kwargs,
            )


def test_health_response_defaults_and_full_fields() -> None:
    minimal = HealthResponse(model_version="v1", model_source="s3")
    assert minimal.eta_model_version == "unloaded"
    assert minimal.eta_model_source == "none"
    assert minimal.fare_quantiles_loaded is False

    full = HealthResponse(
        model_version="v1",
        model_source="s3",
        eta_model_version="v1",
        eta_model_source="s3",
        fare_quantiles_loaded=True,
    )
    assert full.eta_model_version == "v1"
    assert full.eta_model_source == "s3"
    assert full.fare_quantiles_loaded is True
