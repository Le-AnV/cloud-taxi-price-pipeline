"""Unit tests for FeatureEngineeringService."""

from __future__ import annotations

from datetime import datetime

import pytest
from backend.services.feature_engineering_service import (
    MILES_PER_METER,
    FeatureEngineeringService,
)
from backend.services.routing_service import RouteResult

TIMES_SQUARE = (40.7580, -73.9855)
JFK_AIRPORT = (40.6413, -73.7781)


def test_haversine_zero_for_same_point() -> None:
    dist = FeatureEngineeringService._haversine_miles(*TIMES_SQUARE, *TIMES_SQUARE)
    assert dist == pytest.approx(0.0, abs=1e-9)


def test_haversine_is_symmetric() -> None:
    forward = FeatureEngineeringService._haversine_miles(*TIMES_SQUARE, *JFK_AIRPORT)
    reverse = FeatureEngineeringService._haversine_miles(*JFK_AIRPORT, *TIMES_SQUARE)
    assert forward == pytest.approx(reverse, rel=1e-9)


def test_haversine_times_square_to_jfk_distance() -> None:
    dist = FeatureEngineeringService._haversine_miles(*TIMES_SQUARE, *JFK_AIRPORT)
    assert 12.5 <= dist <= 14.5


def test_manhattan_ge_haversine_for_diagonal_nyc_trip() -> None:
    haversine = FeatureEngineeringService._haversine_miles(*TIMES_SQUARE, *JFK_AIRPORT)
    manhattan = FeatureEngineeringService._manhattan_miles(*TIMES_SQUARE, *JFK_AIRPORT)
    assert manhattan >= haversine


def test_build_features_converts_meters_and_passes_through_fields() -> None:
    service = FeatureEngineeringService()
    route = RouteResult(
        distance_meters=1609.344,
        geometry=[[-73.9855, 40.7580], [-73.7781, 40.6413]],
    )
    fixed_time = datetime(2026, 12, 14, 9, 30, 0)  # Monday

    features = service.build_features(
        pickup_latitude=TIMES_SQUARE[0],
        pickup_longitude=TIMES_SQUARE[1],
        dropoff_latitude=JFK_AIRPORT[0],
        dropoff_longitude=JFK_AIRPORT[1],
        vendor_name="Creative Mobile Technologies",
        rate_code_name="Standard Rate",
        route_result=route,
        current_time=fixed_time,
    )

    assert features.trip_distance_miles == pytest.approx(
        1609.344 * MILES_PER_METER, rel=1e-6
    )
    assert features.trip_distance_miles == pytest.approx(1.0, abs=1e-4)
    assert features.pickup_latitude == TIMES_SQUARE[0]
    assert features.pickup_longitude == TIMES_SQUARE[1]
    assert features.dropoff_latitude == JFK_AIRPORT[0]
    assert features.dropoff_longitude == JFK_AIRPORT[1]
    assert features.vendor_name == "Creative Mobile Technologies"
    assert features.rate_code_name == "Standard Rate"
    assert features.weekday == "Monday"
    assert features.haversine_dist > 0
    assert features.manhattan_dist >= features.haversine_dist
