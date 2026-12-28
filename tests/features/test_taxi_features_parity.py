"""Parity & regression tests for the shared taxi_features package."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest
from backend.services.feature_engineering_service import FeatureEngineeringService
from backend.services.routing_service import RouteResult

from taxi_features import (
    ALL_FEATURE_COLUMNS,
    MILES_PER_METER,
    compute_detour_ratio,
    compute_features_dataframe,
    compute_trip_features,
    haversine_miles,
    manhattan_miles,
)

SAMPLE_TRIPS = [
    # Midtown -> JFK (Monday morning rush)
    {
        "trip_distance_miles": 18.2,
        "pickup_latitude": 40.7580,
        "pickup_longitude": -73.9855,
        "dropoff_latitude": 40.6413,
        "dropoff_longitude": -73.7781,
        "vendor_name": "Creative Mobile Technologies",
        "rate_code_name": "JFK",
        "pickup_datetime": datetime(2016, 3, 7, 8, 30, 0),
    },
    # LGA -> Times Square (Tuesday evening rush)
    {
        "trip_distance_miles": 9.8,
        "pickup_latitude": 40.7769,
        "pickup_longitude": -73.8740,
        "dropoff_latitude": 40.7580,
        "dropoff_longitude": -73.9855,
        "vendor_name": "VeriFone Inc",
        "rate_code_name": "Standard Rate",
        "pickup_datetime": datetime(2016, 3, 8, 17, 45, 0),
    },
    # EWR -> SoHo (Wednesday midday)
    {
        "trip_distance_miles": 14.5,
        "pickup_latitude": 40.6895,
        "pickup_longitude": -74.1745,
        "dropoff_latitude": 40.7233,
        "dropoff_longitude": -74.0030,
        "vendor_name": "VeriFone Inc",
        "rate_code_name": "Newark",
        "pickup_datetime": datetime(2016, 3, 9, 13, 15, 0),
    },
    # Same-point trip (detour clamped, bearing 0,0)
    {
        "trip_distance_miles": 0.4,
        "pickup_latitude": 40.7549,
        "pickup_longitude": -73.9840,
        "dropoff_latitude": 40.7549,
        "dropoff_longitude": -73.9840,
        "vendor_name": "Creative Mobile Technologies",
        "rate_code_name": "Standard Rate",
        "pickup_datetime": datetime(2016, 3, 10, 22, 10, 0),
    },
    # Saturday afternoon (weekend, NOT rush)
    {
        "trip_distance_miles": 2.3,
        "pickup_latitude": 40.7306,
        "pickup_longitude": -73.9866,
        "dropoff_latitude": 40.7614,
        "dropoff_longitude": -73.9776,
        "vendor_name": "Creative Mobile Technologies",
        "rate_code_name": "Standard Rate",
        "pickup_datetime": datetime(2016, 3, 12, 17, 0, 0),
    },
    # Sunday early morning (weekend + night)
    {
        "trip_distance_miles": 3.1,
        "pickup_latitude": 40.7420,
        "pickup_longitude": -74.0048,
        "dropoff_latitude": 40.7736,
        "dropoff_longitude": -73.9566,
        "vendor_name": "VeriFone Inc",
        "rate_code_name": "Standard Rate",
        "pickup_datetime": datetime(2016, 3, 13, 1, 15, 0),
    },
    # Low detour ratio clamped to 1.0
    {
        "trip_distance_miles": 1.0,
        "pickup_latitude": 40.7500,
        "pickup_longitude": -73.9900,
        "dropoff_latitude": 40.7900,
        "dropoff_longitude": -73.9600,
        "vendor_name": "Creative Mobile Technologies",
        "rate_code_name": "Negotiated Fare",
        "pickup_datetime": datetime(2016, 3, 11, 20, 0, 0),
    },
    # Late Friday night (boundary hour 5)
    {
        "trip_distance_miles": 5.5,
        "pickup_latitude": 40.7061,
        "pickup_longitude": -74.0087,
        "dropoff_latitude": 40.7580,
        "dropoff_longitude": -73.9855,
        "vendor_name": "VeriFone Inc",
        "rate_code_name": "Standard Rate",
        "pickup_datetime": datetime(2016, 3, 11, 5, 59, 0),
    },
]


def test_scalar_vs_pandas_parity_across_diverse_trips() -> None:
    df = pd.DataFrame(SAMPLE_TRIPS)
    out_df = compute_features_dataframe(df)
    assert list(out_df.columns) == list(ALL_FEATURE_COLUMNS)
    assert len(out_df) == len(SAMPLE_TRIPS)

    for idx, trip in enumerate(SAMPLE_TRIPS):
        scalar = compute_trip_features(**trip).to_dict()
        row = out_df.iloc[idx].to_dict()
        for col in ALL_FEATURE_COLUMNS:
            if isinstance(scalar[col], float):
                assert row[col] == pytest.approx(scalar[col], abs=1e-9), (
                    f"Mismatch at row {idx} col {col}"
                )
            else:
                assert row[col] == scalar[col], f"Mismatch at row {idx} col {col}"


def test_pandas_timezone_aware_utc_converts_to_nyc() -> None:
    utc_dt = datetime(2016, 3, 7, 1, 30, 0, tzinfo=UTC)  # Sunday 20:30 EST
    trip = {**SAMPLE_TRIPS[0], "pickup_datetime": utc_dt}
    df = pd.DataFrame([trip])
    out = compute_features_dataframe(df).iloc[0]

    assert out["weekday"] == "Sunday"
    assert int(out["pickup_hour"]) == 20
    assert int(out["is_weekend"]) == 1
    assert int(out["is_night_hours"]) == 1
    assert int(out["is_rush_hour_window"]) == 0


def test_manhattan_miles_fixes_double_cosine_bug() -> None:
    # 1 degree longitude at 40.75 N ≈ 69.093 * cos(40.75°) ≈ 52.34 miles
    # (the old v1 bug used 53.0 * cos(40.75°) ≈ 40.15 miles).
    dist = manhattan_miles(40.75, -74.0, 40.75, -73.0)
    assert 52.0 <= dist <= 52.7
    assert dist == pytest.approx(haversine_miles(40.75, -74.0, 40.75, -73.0), rel=1e-2)


def test_utc_to_nyc_timezone_normalization_regression() -> None:
    utc_ts = datetime(2016, 3, 7, 1, 30, 0, tzinfo=UTC)  # Sun 2016-03-06 20:30 EST
    feat = compute_trip_features(
        trip_distance_miles=5.0,
        pickup_latitude=40.7580,
        pickup_longitude=-73.9855,
        dropoff_latitude=40.7128,
        dropoff_longitude=-74.0060,
        vendor_name="VeriFone Inc",
        rate_code_name="Standard Rate",
        pickup_datetime=utc_ts,
    )
    assert feat.weekday == "Sunday"
    assert feat.pickup_hour == 20
    assert feat.is_weekend == 1
    assert feat.is_night_hours == 1
    assert feat.is_rush_hour_window == 0


def test_naive_datetime_interpreted_as_nyc_wall_clock() -> None:
    naive_ts = datetime(2016, 3, 7, 8, 30, 0)  # Mon 08:30 NYC
    feat = compute_trip_features(
        trip_distance_miles=5.0,
        pickup_latitude=40.7580,
        pickup_longitude=-73.9855,
        dropoff_latitude=40.7128,
        dropoff_longitude=-74.0060,
        vendor_name="VeriFone Inc",
        rate_code_name="Standard Rate",
        pickup_datetime=naive_ts,
    )
    assert feat.weekday == "Monday"
    assert feat.pickup_hour == 8
    assert feat.is_weekend == 0
    assert feat.is_rush_hour_window == 1
    assert feat.is_night_hours == 0


def test_detour_ratio_clamping_and_same_point_bearing() -> None:
    assert compute_detour_ratio(0.01, 2.0) == pytest.approx(1.0)
    assert compute_detour_ratio(10.0, 0.0) == pytest.approx(5.0)
    assert compute_detour_ratio(3.0, 2.0) == pytest.approx(1.5)

    same = compute_trip_features(**SAMPLE_TRIPS[3])
    assert same.haversine_dist == pytest.approx(0.0, abs=1e-9)
    assert same.bearing_sin == pytest.approx(0.0, abs=1e-9)
    assert same.bearing_cos == pytest.approx(0.0, abs=1e-9)
    assert same.detour_ratio == pytest.approx(5.0)


def test_inference_service_matches_shared_package_identically() -> None:
    service = FeatureEngineeringService()
    trip = SAMPLE_TRIPS[0]
    route = RouteResult(
        distance_meters=trip["trip_distance_miles"] / MILES_PER_METER,
        geometry=[[-73.9855, 40.7580], [-73.7781, 40.6413]],
    )
    served = service.build_features(
        pickup_latitude=trip["pickup_latitude"],
        pickup_longitude=trip["pickup_longitude"],
        dropoff_latitude=trip["dropoff_latitude"],
        dropoff_longitude=trip["dropoff_longitude"],
        vendor_name=trip["vendor_name"],
        rate_code_name=trip["rate_code_name"],
        route_result=route,
        current_time=trip["pickup_datetime"],
    )
    expected = compute_trip_features(**trip)
    assert served.to_dict() == expected.to_dict()
