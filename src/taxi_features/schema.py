"""Schema definitions and typed FeatureVector matching fare_features_v3.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

FEATURE_CONTRACT_VERSION = "3.0.0"

CORE_NUMERIC_FEATURES: tuple[str, ...] = (
    "trip_distance_miles",
    "pickup_latitude",
    "pickup_longitude",
    "dropoff_latitude",
    "dropoff_longitude",
    "manhattan_dist",
    "haversine_dist",
)

TEMPORAL_NUMERIC_FEATURES: tuple[str, ...] = (
    "pickup_hour",
    "hour_sin",
    "hour_cos",
    "is_weekend",
    "is_rush_hour_window",
    "is_night_hours",
)

SPATIAL_NUMERIC_FEATURES: tuple[str, ...] = (
    "pickup_rot_x",
    "pickup_rot_y",
    "dropoff_rot_x",
    "dropoff_rot_y",
    "bearing_sin",
    "bearing_cos",
    "detour_ratio",
    "pickup_dist_jfk",
    "dropoff_dist_jfk",
    "pickup_dist_lga",
    "dropoff_dist_lga",
    "pickup_dist_ewr",
    "dropoff_dist_ewr",
    "pickup_dist_midtown",
    "dropoff_dist_midtown",
)

NUMERIC_FEATURES: tuple[str, ...] = (
    CORE_NUMERIC_FEATURES + TEMPORAL_NUMERIC_FEATURES + SPATIAL_NUMERIC_FEATURES
)

CATEGORICAL_FEATURES: tuple[str, ...] = (
    "vendor_name",
    "rate_code_name",
    "weekday",
)

ALL_FEATURE_COLUMNS: tuple[str, ...] = NUMERIC_FEATURES + CATEGORICAL_FEATURES

FEATURE_GROUPS: dict[str, tuple[str, ...]] = {
    "core": CORE_NUMERIC_FEATURES,
    "temporal": TEMPORAL_NUMERIC_FEATURES,
    "spatial": SPATIAL_NUMERIC_FEATURES,
    "categorical": CATEGORICAL_FEATURES,
}


@dataclass(frozen=True)
class FeatureVector:
    """Single-trip ordered feature vector conforming to fare_features_v3.yaml."""

    trip_distance_miles: float
    pickup_latitude: float
    pickup_longitude: float
    dropoff_latitude: float
    dropoff_longitude: float
    manhattan_dist: float
    haversine_dist: float
    pickup_hour: int
    hour_sin: float
    hour_cos: float
    is_weekend: int
    is_rush_hour_window: int
    is_night_hours: int
    pickup_rot_x: float
    pickup_rot_y: float
    dropoff_rot_x: float
    dropoff_rot_y: float
    bearing_sin: float
    bearing_cos: float
    detour_ratio: float
    pickup_dist_jfk: float
    dropoff_dist_jfk: float
    pickup_dist_lga: float
    dropoff_dist_lga: float
    pickup_dist_ewr: float
    dropoff_dist_ewr: float
    pickup_dist_midtown: float
    dropoff_dist_midtown: float
    vendor_name: str
    rate_code_name: str
    weekday: str

    def to_dict(self) -> dict[str, Any]:
        """Return an ordered dict matching ALL_FEATURE_COLUMNS."""
        return {col: getattr(self, col) for col in ALL_FEATURE_COLUMNS}
