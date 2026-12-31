"""Request and response schemas for prediction endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, confloat


class HealthResponse(BaseModel):
    """Health check response including loaded model metadata."""

    status: Literal["ok"] = "ok"
    model_version: str
    model_source: Literal["s3", "local", "none"]
    eta_model_version: str = "unloaded"
    eta_model_source: Literal["s3", "local", "none"] = "none"
    fare_quantiles_loaded: bool = False


class PredictRequest(BaseModel):
    """Prediction request payload."""

    pickup_latitude: confloat(ge=-90, le=90)
    pickup_longitude: confloat(ge=-180, le=180)
    dropoff_latitude: confloat(ge=-90, le=90)
    dropoff_longitude: confloat(ge=-180, le=180)
    vendor_name: str = Field(min_length=1)
    rate_code_name: str = Field(min_length=1)
    pickup_datetime: datetime | None = Field(
        default=None,
        description=(
            "Optional pickup timestamp (ISO-8601). Naive timestamps are treated "
            "as America/New_York; defaults to current NYC time."
        ),
    )


class PredictResponse(BaseModel):
    """Prediction response payload."""

    predicted_fare: float
    fare_low: float | None = Field(
        default=None,
        ge=0.0,
        description="Lower bound (p10) of the conformalized 80% fare interval in USD.",
    )
    fare_high: float | None = Field(
        default=None,
        ge=0.0,
        description="Upper bound (p90) of the conformalized 80% fare interval in USD.",
    )
    confidence_level: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Nominal coverage level of [fare_low, fare_high] when CQR quantiles "
            "are loaded."
        ),
    )
    predicted_duration_minutes: float | None = Field(
        default=None,
        ge=0.0,
        description=(
            "Predicted trip duration (ETA) in minutes when the ETA model is loaded."
        ),
    )
    trip_distance_miles: float
    currency: Literal["USD"] = "USD"
    route_geometry: list[list[float]]
