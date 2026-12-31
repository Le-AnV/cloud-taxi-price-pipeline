"""API routes for taxi fare inference using cached startup services."""

from __future__ import annotations

from typing import Annotated

from backend.config import Settings, get_settings
from backend.schemas.predict import HealthResponse, PredictRequest, PredictResponse
from backend.services.feature_engineering_service import FeatureEngineeringService
from backend.services.prediction_service import PredictionOutput, PredictionService
from backend.services.routing_service import RoutingService
from fastapi import APIRouter, Depends, HTTPException, Request, status

router = APIRouter()


def get_routing_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> RoutingService:
    """Return cached RoutingService initialized during app lifespan."""
    service = getattr(request.app.state, "routing_service", None)
    if service is None:
        service = RoutingService(settings)
        request.app.state.routing_service = service
    return service


def get_feature_service(request: Request) -> FeatureEngineeringService:
    """Return cached FeatureEngineeringService initialized during app lifespan."""
    service = getattr(request.app.state, "feature_service", None)
    if service is None:
        service = FeatureEngineeringService()
        request.app.state.feature_service = service
    return service


def get_prediction_service(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PredictionService:
    """Return cached PredictionService initialized once during app lifespan."""
    service = getattr(request.app.state, "prediction_service", None)
    if service is None:
        service = PredictionService(settings, allow_missing=True)
        request.app.state.prediction_service = service
    return service


@router.get("/health", response_model=HealthResponse)
async def healthcheck(
    prediction_service: Annotated[PredictionService, Depends(get_prediction_service)],
) -> HealthResponse:
    """Health endpoint exposing loaded model versions, sources, and CQR status."""
    return HealthResponse(
        status="ok",
        model_version=prediction_service.model_version,
        model_source=prediction_service.model_source,
        eta_model_version=getattr(prediction_service, "eta_model_version", "unloaded"),
        eta_model_source=getattr(prediction_service, "eta_model_source", "none"),
        fare_quantiles_loaded=bool(
            getattr(prediction_service, "fare_quantiles_loaded", False)
        ),
    )


@router.post("/predict", response_model=PredictResponse)
async def predict(
    payload: PredictRequest,
    routing_service: Annotated[RoutingService, Depends(get_routing_service)],
    feature_service: Annotated[FeatureEngineeringService, Depends(get_feature_service)],
    prediction_service: Annotated[PredictionService, Depends(get_prediction_service)],
) -> PredictResponse:
    """Run routing, feature engineering, and cached model inference."""
    try:
        route_result = await routing_service.get_route(
            payload.pickup_latitude,
            payload.pickup_longitude,
            payload.dropoff_latitude,
            payload.dropoff_longitude,
        )
        features = feature_service.build_features(
            payload.pickup_latitude,
            payload.pickup_longitude,
            payload.dropoff_latitude,
            payload.dropoff_longitude,
            payload.vendor_name,
            payload.rate_code_name,
            route_result,
            current_time=payload.pickup_datetime,
        )
        if hasattr(prediction_service, "predict_all"):
            output: PredictionOutput = prediction_service.predict_all(features)
        else:
            output = PredictionOutput(
                predicted_fare=prediction_service.predict(features)
            )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    fare_low: float | None = None
    fare_high: float | None = None
    confidence_level: float | None = None
    if output.fare_low is not None and output.fare_high is not None:
        fare_low = round(output.fare_low, 2)
        fare_high = max(fare_low, round(output.fare_high, 2))
        if output.confidence_level is not None:
            confidence_level = round(output.confidence_level, 2)

    predicted_duration_minutes = (
        round(output.predicted_duration_minutes, 1)
        if output.predicted_duration_minutes is not None
        else None
    )

    return PredictResponse(
        predicted_fare=round(output.predicted_fare, 2),
        fare_low=fare_low,
        fare_high=fare_high,
        confidence_level=confidence_level,
        predicted_duration_minutes=predicted_duration_minutes,
        trip_distance_miles=round(features.trip_distance_miles, 2),
        route_geometry=route_result.geometry,
    )
