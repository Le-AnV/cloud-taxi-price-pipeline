"""Canonical constants for NYC Taxi fare feature engineering (contract v3.0.0)."""

from __future__ import annotations

import math
from zoneinfo import ZoneInfo

EARTH_RADIUS_MILES: float = 3958.7613
MILES_PER_METER: float = 0.000621371
MILES_PER_DEG: float = math.pi * EARTH_RADIUS_MILES / 180.0

NYC_TZ = ZoneInfo("America/New_York")

NYC_REF_LAT: float = 40.7580
NYC_REF_LON: float = -73.9855
NYC_REF_COS_LAT: float = math.cos(math.radians(NYC_REF_LAT))

MANHATTAN_ROTATION_DEG: float = 29.0
MANHATTAN_ROTATION_RAD: float = math.radians(MANHATTAN_ROTATION_DEG)
MANHATTAN_COS: float = math.cos(MANHATTAN_ROTATION_RAD)
MANHATTAN_SIN: float = math.sin(MANHATTAN_ROTATION_RAD)

DETOUR_MIN_HAVERSINE_MILES: float = 0.05
DETOUR_RATIO_MIN: float = 1.0
DETOUR_RATIO_MAX: float = 5.0

RUSH_HOURS: frozenset[int] = frozenset({7, 8, 9, 16, 17, 18, 19})

NYC_LANDMARKS: dict[str, tuple[float, float]] = {
    "jfk": (40.6413, -73.7781),
    "lga": (40.7769, -73.8740),
    "ewr": (40.6895, -74.1745),
    "midtown": (40.7549, -73.9840),
}

WEEKDAY_NAMES: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
