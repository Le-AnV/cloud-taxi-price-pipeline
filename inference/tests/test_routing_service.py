"""Unit tests for OSRM RoutingService using respx mocks."""

from __future__ import annotations

import asyncio

import httpx
import pytest
import respx
from backend.config import Settings
from backend.services.routing_service import RouteResult, RoutingService

EXPECTED_PARAMS = {"overview": "full", "geometries": "geojson", "steps": "false"}


def _make_settings() -> Settings:
    return Settings(
        osrm_base_url="https://osrm.example.test",
        osrm_profile="driving",
    )


def test_get_route_success() -> None:
    settings = _make_settings()
    service = RoutingService(settings)
    expected_url = (
        "https://osrm.example.test/route/v1/driving/-73.9855,40.758;-73.7781,40.6413"
    )

    with respx.mock(assert_all_called=True) as mock:
        mock.get(expected_url, params=EXPECTED_PARAMS).mock(
            return_value=httpx.Response(
                200,
                json={
                    "routes": [
                        {
                            "distance": 21500.5,
                            "geometry": {
                                "coordinates": [
                                    [-73.9855, 40.7580],
                                    [-73.7781, 40.6413],
                                ]
                            },
                        }
                    ]
                },
            )
        )
        result = asyncio.run(service.get_route(40.758, -73.9855, 40.6413, -73.7781))

    assert result == RouteResult(
        distance_meters=21500.5,
        geometry=[[-73.9855, 40.7580], [-73.7781, 40.6413]],
    )


def test_get_route_empty_routes_raises_value_error() -> None:
    settings = _make_settings()
    service = RoutingService(settings)
    expected_url = (
        "https://osrm.example.test/route/v1/driving/-73.9855,40.758;-73.7781,40.6413"
    )

    with respx.mock(assert_all_called=True) as mock:
        mock.get(expected_url, params=EXPECTED_PARAMS).mock(
            return_value=httpx.Response(200, json={"routes": []})
        )
        with pytest.raises(ValueError, match=r"Unable to calculate route\."):
            asyncio.run(service.get_route(40.758, -73.9855, 40.6413, -73.7781))


def test_get_route_http_500_propagates_status_error() -> None:
    settings = _make_settings()
    service = RoutingService(settings)
    expected_url = (
        "https://osrm.example.test/route/v1/driving/-73.9855,40.758;-73.7781,40.6413"
    )

    with respx.mock(assert_all_called=True) as mock:
        mock.get(expected_url, params=EXPECTED_PARAMS).mock(
            return_value=httpx.Response(500, text="boom")
        )
        with pytest.raises(httpx.HTTPStatusError):
            asyncio.run(service.get_route(40.758, -73.9855, 40.6413, -73.7781))
