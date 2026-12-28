"""Feature engineering service delegating to the shared taxi_features package."""

from __future__ import annotations

from datetime import datetime

from backend.services.routing_service import RouteResult

from taxi_features import (
    MILES_PER_METER,
    FeatureVector,
    compute_trip_features,
    haversine_miles,
    manhattan_miles,
)

# Preserve historical alias used by routes, tests, and prediction service.
EngineeredFeatures = FeatureVector


class FeatureEngineeringService:
    """Derive model-ready features from raw request data and routing output."""

    @staticmethod
    def _haversine_miles(
        pickup_latitude: float,
        pickup_longitude: float,
        dropoff_latitude: float,
        dropoff_longitude: float,
    ) -> float:
        return haversine_miles(
            pickup_latitude, pickup_longitude, dropoff_latitude, dropoff_longitude
        )

    @staticmethod
    def _manhattan_miles(
        pickup_latitude: float,
        pickup_longitude: float,
        dropoff_latitude: float,
        dropoff_longitude: float,
    ) -> float:
        return manhattan_miles(
            pickup_latitude, pickup_longitude, dropoff_latitude, dropoff_longitude
        )

    def build_features(
        self,
        pickup_latitude: float,
        pickup_longitude: float,
        dropoff_latitude: float,
        dropoff_longitude: float,
        vendor_name: str,
        rate_code_name: str,
        route_result: RouteResult,
        current_time: datetime | None = None,
    ) -> EngineeredFeatures:
        """Create model input features from raw coordinates and metadata."""
        trip_distance_miles = route_result.distance_meters * MILES_PER_METER
        return compute_trip_features(
            trip_distance_miles=trip_distance_miles,
            pickup_latitude=pickup_latitude,
            pickup_longitude=pickup_longitude,
            dropoff_latitude=dropoff_latitude,
            dropoff_longitude=dropoff_longitude,
            vendor_name=vendor_name,
            rate_code_name=rate_code_name,
            pickup_datetime=current_time,
        )
