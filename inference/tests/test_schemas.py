"""Unit tests for request and response Pydantic schemas."""

from __future__ import annotations

import pytest
from backend.schemas.predict import PredictRequest, PredictResponse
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
    assert len(resp.route_geometry) == 2
