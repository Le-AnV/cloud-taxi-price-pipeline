"""Spark vs scalar parity tests for taxi_features.spark.add_trip_features_spark."""

from __future__ import annotations

from datetime import datetime

import pytest

from taxi_features import ALL_FEATURE_COLUMNS, compute_trip_features
from taxi_features.spark import add_trip_features_spark

pytestmark = pytest.mark.spark

SPARK_SAMPLE_TRIPS = [
    (
        18.2,
        40.7580,
        -73.9855,
        40.6413,
        -73.7781,
        "Creative Mobile Technologies",
        "JFK",
        datetime(2016, 3, 7, 8, 30, 0),  # Monday rush
    ),
    (
        0.4,
        40.7549,
        -73.9840,
        40.7549,
        -73.9840,
        "VeriFone Inc",
        "Standard Rate",
        datetime(2016, 3, 12, 17, 0, 0),  # Saturday (spark dayofweek=7)
    ),
    (
        3.1,
        40.7420,
        -74.0048,
        40.7736,
        -73.9566,
        "VeriFone Inc",
        "Standard Rate",
        datetime(2016, 3, 13, 1, 15, 0),  # Sunday night (spark dayofweek=1)
    ),
]


def test_spark_features_match_scalar_reference() -> None:
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.master("local[1]")
        .appName("taxi-features-parity-test")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    try:
        cols = [
            "trip_distance_miles",
            "pickup_latitude",
            "pickup_longitude",
            "dropoff_latitude",
            "dropoff_longitude",
            "vendor_name",
            "rate_code_name",
            "pickup_datetime",
        ]
        spark_df = spark.createDataFrame(SPARK_SAMPLE_TRIPS, schema=cols)
        rows = add_trip_features_spark(spark_df).select(*ALL_FEATURE_COLUMNS).collect()
        assert len(rows) == len(SPARK_SAMPLE_TRIPS)

        for idx, trip in enumerate(SPARK_SAMPLE_TRIPS):
            expected = compute_trip_features(*trip).to_dict()
            actual = rows[idx].asDict()
            for col in ALL_FEATURE_COLUMNS:
                if isinstance(expected[col], float):
                    assert actual[col] == pytest.approx(expected[col], abs=1e-6), (
                        f"Spark parity mismatch row={idx} col={col}"
                    )
                else:
                    assert actual[col] == expected[col], (
                        f"Spark parity mismatch row={idx} col={col}"
                    )
    finally:
        spark.stop()
