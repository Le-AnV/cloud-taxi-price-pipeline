"""Model loading (S3 registry or local fallback) and prediction service."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import joblib
import numpy as np
import pandas as pd
from backend.config import Settings
from backend.services.feature_engineering_service import EngineeredFeatures

from taxi_features.schema import (
    ALL_FEATURE_COLUMNS,
    CATEGORICAL_FEATURES,
    FEATURE_CONTRACT_VERSION,
    NUMERIC_FEATURES,
)

logger = logging.getLogger(__name__)

FEATURE_NUMERIC_COLS = list(NUMERIC_FEATURES)
FEATURE_CATEGORICAL_COLS = list(CATEGORICAL_FEATURES)
FEATURE_COLUMNS = list(ALL_FEATURE_COLUMNS)


class PredictionService:
    """Load the fare prediction artifact once and serve cached predictions."""

    def __init__(self, settings: Settings, *, allow_missing: bool = False) -> None:
        self._settings = settings
        self.model_version: str = "unloaded"
        self.model_source: str = "none"
        self.manifest: dict[str, Any] | None = None
        self._artifact: Any = self._load_artifact(allow_missing=allow_missing)

    def _download_from_s3_registry(self) -> tuple[Path, dict[str, Any]]:
        import boto3

        base_uri = str(self._settings.model_registry_s3_uri).rstrip("/")
        version = self._settings.model_version
        version_uri = f"{base_uri}/{version}"

        cache_dir = self._settings.model_cache_dir / version
        cache_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = cache_dir / "manifest.json"
        model_path = cache_dir / "model.joblib"

        s3 = boto3.client("s3", region_name=self._settings.aws_region)
        for remote_name, local_path in (
            ("manifest.json", manifest_path),
            ("model.joblib", model_path),
        ):
            parsed = urlparse(f"{version_uri}/{remote_name}")
            s3.download_file(parsed.netloc, parsed.path.lstrip("/"), str(local_path))

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        contract_ver = manifest.get("feature_contract_version")
        if contract_ver != FEATURE_CONTRACT_VERSION:
            raise ValueError(
                f"Model contract version mismatch: manifest={contract_ver!r}, "
                f"service={FEATURE_CONTRACT_VERSION!r}"
            )
        return model_path, manifest

    def _resolve_local_model_path(self) -> Path | None:
        if self._settings.model_path.exists():
            return self._settings.model_path
        if self._settings.fallback_model_path.exists():
            logger.warning(
                "Primary model not found, using fallback model at %s",
                self._settings.fallback_model_path,
            )
            return self._settings.fallback_model_path
        return None

    def _load_artifact(self, *, allow_missing: bool) -> Any:
        if self._settings.model_registry_s3_uri:
            logger.info(
                "Loading model %s from S3 registry %s",
                self._settings.model_version,
                self._settings.model_registry_s3_uri,
            )
            model_path, manifest = self._download_from_s3_registry()
            artifact = joblib.load(model_path)
            self.model_version = str(manifest["model_version"])
            self.model_source = "s3"
            self.manifest = manifest
            return artifact

        local_path = self._resolve_local_model_path()
        if local_path is not None:
            logger.info("Loading model from local path %s", local_path)
            artifact = joblib.load(local_path)
            self.model_version = self._settings.model_version
            self.model_source = "local"
            return artifact

        if allow_missing:
            logger.warning("No model configured or found; starting in unloaded mode.")
            self.model_version = "unloaded"
            self.model_source = "none"
            return None

        raise FileNotFoundError("No trained model file was found.")

    def predict(self, features: EngineeredFeatures) -> float:
        """Predict fare amount (USD) using the cached in-memory artifact."""
        if self._artifact is None:
            raise RuntimeError("No fare prediction model is loaded.")

        frame = pd.DataFrame([features.to_dict()], columns=FEATURE_COLUMNS)
        if (
            isinstance(self._artifact, dict)
            and self._artifact.get("artifact_format") == "taxi_fare_serving_v1"
        ):
            cols = self._artifact["feature_columns"]
            x_mat = np.asarray(
                self._artifact["preprocessor"].transform(frame[cols]),
                dtype=np.float32,
            )
            raw = float(self._artifact["model"].predict(x_mat)[0])
            if self._artifact.get("use_log1p", False):
                smear = float(self._artifact.get("smearing_factor", 1.0))
                raw = smear * float(np.exp(np.clip(raw, -5.0, 8.0))) - 1.0
            min_fare = float(self._artifact.get("min_fare", 2.50))
            return max(min_fare, raw)

        prediction = self._artifact.predict(frame)
        return float(prediction[0])
