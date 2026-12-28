"""Scalar and vectorized Pandas feature engineering matching fare_features_v3.yaml."""

from __future__ import annotations

import math
from datetime import datetime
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
    NYC_TZ,
    RUSH_HOURS,
    WEEKDAY_NAMES,
)
from taxi_features.schema import ALL_FEATURE_COLUMNS, FeatureVector

if TYPE_CHECKING:
    import pandas as pd


def normalize_nyc_datetime(dt: datetime | None) -> datetime:
    """Normalize a timestamp to America/New_York wall-clock time.

    - ``None`` uses the current NYC time.
    - Timezone-aware timestamps are converted to ``America/New_York``.
    - Timezone-naive timestamps are assumed to already represent NYC local wall-clock
      time (matching ``taxi_gold.fact_trips``).
    """
    if dt is None:
        return datetime.now(NYC_TZ)
    if dt.tzinfo is not None:
        return dt.astimezone(NYC_TZ)
    return dt.replace(tzinfo=NYC_TZ)


def haversine_miles(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Compute great-circle distance in statute miles."""
    r_lat1 = math.radians(lat1)
    r_lon1 = math.radians(lon1)
    r_lat2 = math.radians(lat2)
    r_lon2 = math.radians(lon2)
    dlat = r_lat2 - r_lat1
    dlon = r_lon2 - r_lon1
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(r_lat1) * math.cos(r_lat2) * math.sin(dlon / 2.0) ** 2
    )
    a = min(1.0, max(0.0, a))
    return 2.0 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def manhattan_miles(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Compute L1 Manhattan distance in statute miles with single cos(mid_lat)."""
    north_south_miles = abs(lat2 - lat1) * MILES_PER_DEG
    mid_lat_rad = math.radians((lat1 + lat2) / 2.0)
    east_west_miles = abs(lon2 - lon1) * MILES_PER_DEG * math.cos(mid_lat_rad)
    return north_south_miles + east_west_miles


def rotate_nyc_coordinates(lat: float, lon: float) -> tuple[float, float]:
    """Rotate coordinates by 29 degrees in local tangent miles around Midtown/TSQ."""
    x_mi = (lon - NYC_REF_LON) * MILES_PER_DEG * NYC_REF_COS_LAT
    y_mi = (lat - NYC_REF_LAT) * MILES_PER_DEG
    rot_x = x_mi * MANHATTAN_COS - y_mi * MANHATTAN_SIN
    rot_y = x_mi * MANHATTAN_SIN + y_mi * MANHATTAN_COS
    return rot_x, rot_y


def bearing_sin_cos(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> tuple[float, float]:
    """Compute (sin, cos) of initial spherical bearing; (0.0, 0.0) if same point."""
    if lat1 == lat2 and lon1 == lon2:
        return 0.0, 0.0
    r_lat1 = math.radians(lat1)
    r_lat2 = math.radians(lat2)
    dlon = math.radians(lon2 - lon1)
    y = math.sin(dlon) * math.cos(r_lat2)
    x = math.cos(r_lat1) * math.sin(r_lat2) - math.sin(r_lat1) * math.cos(
        r_lat2
    ) * math.cos(dlon)
    theta = math.atan2(y, x)
    return math.sin(theta), math.cos(theta)


def compute_detour_ratio(trip_distance_miles: float, haversine_dist: float) -> float:
    """Compute clipped road-to-straight-line detour ratio."""
    raw = trip_distance_miles / max(haversine_dist, DETOUR_MIN_HAVERSINE_MILES)
    return min(DETOUR_RATIO_MAX, max(DETOUR_RATIO_MIN, raw))


def compute_trip_features(
    trip_distance_miles: float,
    pickup_latitude: float,
    pickup_longitude: float,
    dropoff_latitude: float,
    dropoff_longitude: float,
    vendor_name: str,
    rate_code_name: str,
    pickup_datetime: datetime | None = None,
) -> FeatureVector:
    """Compute the full 31-feature vector for a single trip."""
    nyc_dt = normalize_nyc_datetime(pickup_datetime)
    pickup_hour = int(nyc_dt.hour)
    angle = 2.0 * math.pi * pickup_hour / 24.0
    hour_sin = math.sin(angle)
    hour_cos = math.cos(angle)
    py_weekday = nyc_dt.weekday()  # 0=Monday .. 6=Sunday
    is_weekend = 1 if py_weekday >= 5 else 0
    is_rush_hour_window = 1 if (not is_weekend and pickup_hour in RUSH_HOURS) else 0
    is_night_hours = 1 if (pickup_hour >= 20 or pickup_hour < 6) else 0
    weekday = WEEKDAY_NAMES[py_weekday]

    hav = haversine_miles(
        pickup_latitude, pickup_longitude, dropoff_latitude, dropoff_longitude
    )
    man = manhattan_miles(
        pickup_latitude, pickup_longitude, dropoff_latitude, dropoff_longitude
    )
    p_rot_x, p_rot_y = rotate_nyc_coordinates(pickup_latitude, pickup_longitude)
    d_rot_x, d_rot_y = rotate_nyc_coordinates(dropoff_latitude, dropoff_longitude)
    b_sin, b_cos = bearing_sin_cos(
        pickup_latitude, pickup_longitude, dropoff_latitude, dropoff_longitude
    )
    detour = compute_detour_ratio(trip_distance_miles, hav)

    jfk_lat, jfk_lon = NYC_LANDMARKS["jfk"]
    lga_lat, lga_lon = NYC_LANDMARKS["lga"]
    ewr_lat, ewr_lon = NYC_LANDMARKS["ewr"]
    mid_lat, mid_lon = NYC_LANDMARKS["midtown"]

    return FeatureVector(
        trip_distance_miles=float(trip_distance_miles),
        pickup_latitude=float(pickup_latitude),
        pickup_longitude=float(pickup_longitude),
        dropoff_latitude=float(dropoff_latitude),
        dropoff_longitude=float(dropoff_longitude),
        manhattan_dist=man,
        haversine_dist=hav,
        pickup_hour=pickup_hour,
        hour_sin=hour_sin,
        hour_cos=hour_cos,
        is_weekend=is_weekend,
        is_rush_hour_window=is_rush_hour_window,
        is_night_hours=is_night_hours,
        pickup_rot_x=p_rot_x,
        pickup_rot_y=p_rot_y,
        dropoff_rot_x=d_rot_x,
        dropoff_rot_y=d_rot_y,
        bearing_sin=b_sin,
        bearing_cos=b_cos,
        detour_ratio=detour,
        pickup_dist_jfk=haversine_miles(
            pickup_latitude, pickup_longitude, jfk_lat, jfk_lon
        ),
        dropoff_dist_jfk=haversine_miles(
            dropoff_latitude, dropoff_longitude, jfk_lat, jfk_lon
        ),
        pickup_dist_lga=haversine_miles(
            pickup_latitude, pickup_longitude, lga_lat, lga_lon
        ),
        dropoff_dist_lga=haversine_miles(
            dropoff_latitude, dropoff_longitude, lga_lat, lga_lon
        ),
        pickup_dist_ewr=haversine_miles(
            pickup_latitude, pickup_longitude, ewr_lat, ewr_lon
        ),
        dropoff_dist_ewr=haversine_miles(
            dropoff_latitude, dropoff_longitude, ewr_lat, ewr_lon
        ),
        pickup_dist_midtown=haversine_miles(
            pickup_latitude, pickup_longitude, mid_lat, mid_lon
        ),
        dropoff_dist_midtown=haversine_miles(
            dropoff_latitude, dropoff_longitude, mid_lat, mid_lon
        ),
        vendor_name=str(vendor_name),
        rate_code_name=str(rate_code_name),
        weekday=weekday,
    )


def compute_features_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Vectorized Pandas/NumPy implementation matching ``compute_trip_features``.

    Input DataFrame must contain:
      ``trip_distance_miles``, ``pickup_latitude``, ``pickup_longitude``,
      ``dropoff_latitude``, ``dropoff_longitude``, ``vendor_name``,
      ``rate_code_name``, ``pickup_datetime``.
    """
    import numpy as np
    import pandas as pd

    def _hav_vec(
        lat1: np.ndarray, lon1: np.ndarray, lat2: np.ndarray, lon2: np.ndarray
    ) -> np.ndarray:
        r_lat1 = np.radians(lat1)
        r_lon1 = np.radians(lon1)
        r_lat2 = np.radians(lat2)
        r_lon2 = np.radians(lon2)
        dlat = r_lat2 - r_lat1
        dlon = r_lon2 - r_lon1
        a = (
            np.sin(dlat / 2.0) ** 2
            + np.cos(r_lat1) * np.cos(r_lat2) * np.sin(dlon / 2.0) ** 2
        )
        a = np.clip(a, 0.0, 1.0)
        return 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))

    def _rot_vec(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        x_mi = (lon - NYC_REF_LON) * MILES_PER_DEG * NYC_REF_COS_LAT
        y_mi = (lat - NYC_REF_LAT) * MILES_PER_DEG
        rot_x = x_mi * MANHATTAN_COS - y_mi * MANHATTAN_SIN
        rot_y = x_mi * MANHATTAN_SIN + y_mi * MANHATTAN_COS
        return rot_x, rot_y

    trip_dist = df["trip_distance_miles"].to_numpy(dtype=np.float64)
    p_lat = df["pickup_latitude"].to_numpy(dtype=np.float64)
    p_lon = df["pickup_longitude"].to_numpy(dtype=np.float64)
    d_lat = df["dropoff_latitude"].to_numpy(dtype=np.float64)
    d_lon = df["dropoff_longitude"].to_numpy(dtype=np.float64)

    hav = _hav_vec(p_lat, p_lon, d_lat, d_lon)
    mid_lat_rad = np.radians((p_lat + d_lat) / 2.0)
    man = np.abs(d_lat - p_lat) * MILES_PER_DEG + np.abs(
        d_lon - p_lon
    ) * MILES_PER_DEG * np.cos(mid_lat_rad)

    p_rot_x, p_rot_y = _rot_vec(p_lat, p_lon)
    d_rot_x, d_rot_y = _rot_vec(d_lat, d_lon)

    same_point = (p_lat == d_lat) & (p_lon == d_lon)
    r_p_lat = np.radians(p_lat)
    r_d_lat = np.radians(d_lat)
    dlon = np.radians(d_lon - p_lon)
    by = np.sin(dlon) * np.cos(r_d_lat)
    bx = np.cos(r_p_lat) * np.sin(r_d_lat) - np.sin(r_p_lat) * np.cos(r_d_lat) * np.cos(
        dlon
    )
    theta = np.arctan2(by, bx)
    b_sin = np.where(same_point, 0.0, np.sin(theta))
    b_cos = np.where(same_point, 0.0, np.cos(theta))

    detour = np.clip(
        trip_dist / np.maximum(hav, DETOUR_MIN_HAVERSINE_MILES),
        DETOUR_RATIO_MIN,
        DETOUR_RATIO_MAX,
    )

    raw_dt = df["pickup_datetime"]
    if isinstance(raw_dt.dtype, pd.DatetimeTZDtype):
        dt_nyc = raw_dt.dt.tz_convert(NYC_TZ)
    elif raw_dt.dtype == object:
        dt_nyc = pd.Series(
            [normalize_nyc_datetime(val) for val in raw_dt],
            index=df.index,
        )
        pickup_hour = dt_nyc.map(lambda d: d.hour).to_numpy(dtype=np.int64)
        py_weekday = dt_nyc.map(lambda d: d.weekday()).to_numpy(dtype=np.int64)
        weekday_arr = np.array([WEEKDAY_NAMES[i] for i in py_weekday], dtype=object)
        dt_nyc = None
    else:
        # Naive timestamps represent NYC local wall-clock time; avoid DST
        # localize errors (e.g. 2016-03-13 02:00 spring-forward) when extracting
        # wall-clock hour and weekday.
        dt_nyc = pd.to_datetime(raw_dt)

    if dt_nyc is not None:
        pickup_hour = dt_nyc.dt.hour.to_numpy(dtype=np.int64)
        py_weekday = dt_nyc.dt.day_of_week.to_numpy(dtype=np.int64)
        weekday_arr = np.array([WEEKDAY_NAMES[i] for i in py_weekday], dtype=object)

    angle = 2.0 * np.pi * pickup_hour / 24.0
    hour_sin = np.sin(angle)
    hour_cos = np.cos(angle)
    is_weekend = (py_weekday >= 5).astype(np.int64)
    is_rush = ((is_weekend == 0) & np.isin(pickup_hour, list(RUSH_HOURS))).astype(
        np.int64
    )
    is_night = ((pickup_hour >= 20) | (pickup_hour < 6)).astype(np.int64)

    out: dict[str, object] = {
        "trip_distance_miles": trip_dist,
        "pickup_latitude": p_lat,
        "pickup_longitude": p_lon,
        "dropoff_latitude": d_lat,
        "dropoff_longitude": d_lon,
        "manhattan_dist": man,
        "haversine_dist": hav,
        "pickup_hour": pickup_hour,
        "hour_sin": hour_sin,
        "hour_cos": hour_cos,
        "is_weekend": is_weekend,
        "is_rush_hour_window": is_rush,
        "is_night_hours": is_night,
        "pickup_rot_x": p_rot_x,
        "pickup_rot_y": p_rot_y,
        "dropoff_rot_x": d_rot_x,
        "dropoff_rot_y": d_rot_y,
        "bearing_sin": b_sin,
        "bearing_cos": b_cos,
        "detour_ratio": detour,
    }

    for name, (lm_lat, lm_lon) in NYC_LANDMARKS.items():
        lat_arr = np.full(len(df), lm_lat, dtype=np.float64)
        lon_arr = np.full(len(df), lm_lon, dtype=np.float64)
        out[f"pickup_dist_{name}"] = _hav_vec(p_lat, p_lon, lat_arr, lon_arr)
        out[f"dropoff_dist_{name}"] = _hav_vec(d_lat, d_lon, lat_arr, lon_arr)

    out["vendor_name"] = df["vendor_name"].astype(str).to_numpy()
    out["rate_code_name"] = df["rate_code_name"].astype(str).to_numpy()
    out["weekday"] = weekday_arr

    return pd.DataFrame(out, index=df.index, columns=list(ALL_FEATURE_COLUMNS))
