"""Native PySpark SQL expressions matching taxi_features.engineering (no UDFs)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from taxi_features.constants import (
    DETOUR_MIN_HAVERSINE_MILES,
    DETOUR_RATIO_MAX,
    DETOUR_RATIO_MIN,
    EARTH_RADIUS_MILES,
    MANHATTAN_COS,
    MANHATTAN_SIN,
    MILES_PER_DEG,
    NYC_LANDMARKS,
    NYC_REF_COS_LAT,
    NYC_REF_LAT,
    NYC_REF_LON,
    RUSH_HOURS,
)

if TYPE_CHECKING:
    from pyspark.sql import Column, DataFrame


def _haversine_col(lat1: Column, lon1: Column, lat2: Column, lon2: Column) -> Column:
    from pyspark.sql import functions as F

    r_lat1 = F.radians(lat1)
    r_lon1 = F.radians(lon1)
    r_lat2 = F.radians(lat2)
    r_lon2 = F.radians(lon2)
    dlat = r_lat2 - r_lat1
    dlon = r_lon2 - r_lon1
    a = F.pow(F.sin(dlat / F.lit(2.0)), 2) + F.cos(r_lat1) * F.cos(r_lat2) * F.pow(
        F.sin(dlon / F.lit(2.0)), 2
    )
    a_clamped = F.least(F.lit(1.0), F.greatest(F.lit(0.0), a))
    return F.lit(2.0 * EARTH_RADIUS_MILES) * F.asin(F.sqrt(a_clamped))


def _rotate_cols(lat: Column, lon: Column) -> tuple[Column, Column]:
    from pyspark.sql import functions as F

    x_mi = (lon - F.lit(NYC_REF_LON)) * F.lit(MILES_PER_DEG * NYC_REF_COS_LAT)
    y_mi = (lat - F.lit(NYC_REF_LAT)) * F.lit(MILES_PER_DEG)
    rot_x = x_mi * F.lit(MANHATTAN_COS) - y_mi * F.lit(MANHATTAN_SIN)
    rot_y = x_mi * F.lit(MANHATTAN_SIN) + y_mi * F.lit(MANHATTAN_COS)
    return rot_x, rot_y


def add_trip_features_spark(df: DataFrame) -> DataFrame:
    """Append all derived v3 feature columns using native Spark SQL expressions.

    Assumes ``df`` contains NYC local wall-clock ``pickup_datetime`` (as stored in
    ``taxi_gold.fact_trips``) plus ``trip_distance_miles``, pickup/dropoff coordinates,
    ``vendor_name``, and ``rate_code_name``.
    """
    from pyspark.sql import functions as F

    p_lat = F.col("pickup_latitude").cast("double")
    p_lon = F.col("pickup_longitude").cast("double")
    d_lat = F.col("dropoff_latitude").cast("double")
    d_lon = F.col("dropoff_longitude").cast("double")
    trip_dist = F.col("trip_distance_miles").cast("double")

    hav = _haversine_col(p_lat, p_lon, d_lat, d_lon)
    mid_lat_rad = F.radians((p_lat + d_lat) / F.lit(2.0))
    man = F.abs(d_lat - p_lat) * F.lit(MILES_PER_DEG) + (
        F.abs(d_lon - p_lon) * F.lit(MILES_PER_DEG) * F.cos(mid_lat_rad)
    )

    p_rot_x, p_rot_y = _rotate_cols(p_lat, p_lon)
    d_rot_x, d_rot_y = _rotate_cols(d_lat, d_lon)

    same_point = (p_lat == d_lat) & (p_lon == d_lon)
    r_p_lat = F.radians(p_lat)
    r_d_lat = F.radians(d_lat)
    dlon = F.radians(d_lon - p_lon)
    by = F.sin(dlon) * F.cos(r_d_lat)
    bx = F.cos(r_p_lat) * F.sin(r_d_lat) - F.sin(r_p_lat) * F.cos(r_d_lat) * F.cos(dlon)
    theta = F.atan2(by, bx)
    b_sin = F.when(same_point, F.lit(0.0)).otherwise(F.sin(theta))
    b_cos = F.when(same_point, F.lit(0.0)).otherwise(F.cos(theta))

    detour = F.least(
        F.lit(DETOUR_RATIO_MAX),
        F.greatest(
            F.lit(DETOUR_RATIO_MIN),
            trip_dist / F.greatest(hav, F.lit(DETOUR_MIN_HAVERSINE_MILES)),
        ),
    )

    pickup_hour = F.hour(F.col("pickup_datetime")).cast("long")
    angle = F.lit(2.0 * math.pi / 24.0) * pickup_hour.cast("double")
    # Spark dayofweek(): 1=Sunday, 2=Monday, ..., 7=Saturday
    spark_dow = F.dayofweek(F.col("pickup_datetime"))
    is_weekend = F.when(spark_dow.isin(1, 7), F.lit(1)).otherwise(F.lit(0)).cast("long")
    is_rush = (
        F.when(
            (is_weekend == 0) & pickup_hour.isin(*sorted(RUSH_HOURS)),
            F.lit(1),
        )
        .otherwise(F.lit(0))
        .cast("long")
    )
    is_night = (
        F.when((pickup_hour >= 20) | (pickup_hour < 6), F.lit(1))
        .otherwise(F.lit(0))
        .cast("long")
    )
    weekday = (
        F.when(spark_dow == 1, F.lit("Sunday"))
        .when(spark_dow == 2, F.lit("Monday"))
        .when(spark_dow == 3, F.lit("Tuesday"))
        .when(spark_dow == 4, F.lit("Wednesday"))
        .when(spark_dow == 5, F.lit("Thursday"))
        .when(spark_dow == 6, F.lit("Friday"))
        .otherwise(F.lit("Saturday"))
    )

    result = (
        df.withColumn("manhattan_dist", man)
        .withColumn("haversine_dist", hav)
        .withColumn("pickup_hour", pickup_hour)
        .withColumn("hour_sin", F.sin(angle))
        .withColumn("hour_cos", F.cos(angle))
        .withColumn("is_weekend", is_weekend)
        .withColumn("is_rush_hour_window", is_rush)
        .withColumn("is_night_hours", is_night)
        .withColumn("pickup_rot_x", p_rot_x)
        .withColumn("pickup_rot_y", p_rot_y)
        .withColumn("dropoff_rot_x", d_rot_x)
        .withColumn("dropoff_rot_y", d_rot_y)
        .withColumn("bearing_sin", b_sin)
        .withColumn("bearing_cos", b_cos)
        .withColumn("detour_ratio", detour)
        .withColumn("weekday", weekday)
    )

    for name, (lm_lat, lm_lon) in NYC_LANDMARKS.items():
        result = result.withColumn(
            f"pickup_dist_{name}",
            _haversine_col(p_lat, p_lon, F.lit(lm_lat), F.lit(lm_lon)),
        ).withColumn(
            f"dropoff_dist_{name}",
            _haversine_col(d_lat, d_lon, F.lit(lm_lat), F.lit(lm_lon)),
        )

    return result
