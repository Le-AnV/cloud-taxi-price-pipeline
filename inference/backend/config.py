"""Backend configuration for the NYC taxi fare inference service."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "NYC Taxi Fare Inference API"
    api_v1_prefix: str = "/api/v1"
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    log_level: str = "INFO"

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )
    model_path: Path = Path("models/gradient_boosting_model_v3.pkl")
    fallback_model_path: Path = Path("models/random_forest_model_v3.pkl")
    model_registry_s3_uri: str | None = None
    model_version: str = "v1"
    enable_fare_quantiles: bool = True
    fare_quantiles_path: Path | None = None
    eta_model_path: Path | None = None
    eta_model_registry_s3_uri: str | None = None
    eta_model_version: str = "v1"
    model_cache_dir: Path = Path("/tmp/taxi_model_cache")
    aws_region: str = "us-east-1"
    osrm_base_url: AnyHttpUrl = "https://router.project-osrm.org"
    osrm_profile: str = "driving"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""

    return Settings()
