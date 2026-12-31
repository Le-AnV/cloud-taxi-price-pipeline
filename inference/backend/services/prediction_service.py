"""Model loading (S3 registry or local fallback) and prediction service."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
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

_REQUIRED_QUANTILE_KEYS = frozenset(
    {"feature_columns", "preprocessor", "model_p10", "model_p90", "q_hat"}
)
_MISSING_S3_ERROR_CODES = frozenset({"404", "NoSuchKey", "NotFound"})


@dataclass(frozen=True)
class PredictionOutput:
    """Combined fare, optional CQR interval, and optional ETA prediction."""

    predicted_fare: float
    fare_low: float | None = None
    fare_high: float | None = None
    confidence_level: float | None = None
    predicted_duration_minutes: float | None = None


def _is_missing_s3_error(exc: Exception) -> bool:
    """Return True for S3 404 / NoSuchKey / NotFound ClientError responses."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    code = str(response.get("Error", {}).get("Code", ""))
    return code in _MISSING_S3_ERROR_CODES


def _validate_quantiles_artifact(artifact: Any) -> dict[str, Any]:
    """Validate a self-contained taxi_quantile_serving_v1 dict artifact."""
    if not isinstance(artifact, dict):
        raise ValueError(
            f"Quantiles artifact must be a dict, got {type(artifact).__name__}."
        )
    if artifact.get("artifact_format") != "taxi_quantile_serving_v1":
        raise ValueError(
            "Unsupported quantiles artifact format: "
            f"{artifact.get('artifact_format')!r}"
        )
    missing = sorted(_REQUIRED_QUANTILE_KEYS - set(artifact.keys()))
    if missing:
        raise ValueError(f"Quantiles artifact missing required keys: {missing}")
    contract_ver = artifact.get("feature_contract_version")
    if contract_ver is not None and contract_ver != FEATURE_CONTRACT_VERSION:
        raise ValueError(
            f"Quantiles contract version mismatch: artifact={contract_ver!r}, "
            f"service={FEATURE_CONTRACT_VERSION!r}"
        )
    return artifact


class PredictionService:
    """Load fare, optional CQR quantile, and optional ETA artifacts once."""

    def __init__(self, settings: Settings, *, allow_missing: bool = False) -> None:
        self._settings = settings
        self.model_version: str = "unloaded"
        self.model_source: Literal["s3", "local", "none"] = "none"
        self.manifest: dict[str, Any] | None = None
        self.eta_model_version: str = "unloaded"
        self.eta_model_source: Literal["s3", "local", "none"] = "none"
        self.eta_manifest: dict[str, Any] | None = None
        self.fare_quantiles_loaded: bool = False

        self._artifact: Any = self._load_artifact(allow_missing=allow_missing)
        self._quantiles_artifact: dict[str, Any] | None = self._load_fare_quantiles()
        self.fare_quantiles_loaded = self._quantiles_artifact is not None
        self._eta_artifact: Any = self._load_eta_artifact(allow_missing=allow_missing)

    def _download_registry_bundle(
        self,
        registry_s3_uri: str,
        version: str,
        cache_dir: Path,
    ) -> tuple[Path, dict[str, Any]]:
        import boto3

        base_uri = str(registry_s3_uri).rstrip("/")
        version_uri = f"{base_uri}/{version}"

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

    def _download_from_s3_registry(self) -> tuple[Path, dict[str, Any]]:
        return self._download_registry_bundle(
            str(self._settings.model_registry_s3_uri),
            self._settings.model_version,
            self._settings.model_cache_dir / self._settings.model_version,
        )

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

    def _load_fare_quantiles(self) -> dict[str, Any] | None:
        if not self._settings.enable_fare_quantiles:
            return None

        if self._settings.fare_quantiles_path is not None:
            local_q = self._settings.fare_quantiles_path
            if local_q.exists():
                logger.info("Loading fare CQR quantiles from local path %s", local_q)
                return _validate_quantiles_artifact(joblib.load(local_q))
            logger.warning("Configured fare quantiles path not found: %s", local_q)
            return None

        if not self._settings.model_registry_s3_uri:
            return None

        import boto3

        base_uri = str(self._settings.model_registry_s3_uri).rstrip("/")
        version = self._settings.model_version
        cache_dir = self._settings.model_cache_dir / version
        cache_dir.mkdir(parents=True, exist_ok=True)
        local_q = cache_dir / "quantiles.joblib"
        parsed = urlparse(f"{base_uri}/{version}/quantiles.joblib")
        s3 = boto3.client("s3", region_name=self._settings.aws_region)
        try:
            s3.download_file(parsed.netloc, parsed.path.lstrip("/"), str(local_q))
        except Exception as exc:
            if isinstance(exc, FileNotFoundError) or _is_missing_s3_error(exc):
                if local_q.exists() and local_q.stat().st_size == 0:
                    local_q.unlink()
                logger.warning(
                    "Fare CQR quantiles not found at s3://%s/%s; "
                    "serving point estimates only.",
                    parsed.netloc,
                    parsed.path.lstrip("/"),
                )
                return None
            raise

        logger.info(
            "Loaded fare CQR quantiles from s3://%s/%s",
            parsed.netloc,
            parsed.path.lstrip("/"),
        )
        return _validate_quantiles_artifact(joblib.load(local_q))

    def _load_eta_artifact(self, *, allow_missing: bool) -> Any:
        if self._settings.eta_model_registry_s3_uri:
            logger.info(
                "Loading ETA model %s from S3 registry %s",
                self._settings.eta_model_version,
                self._settings.eta_model_registry_s3_uri,
            )
            eta_cache = (
                self._settings.model_cache_dir
                / "eta"
                / self._settings.eta_model_version
            )
            eta_path, eta_manifest = self._download_registry_bundle(
                str(self._settings.eta_model_registry_s3_uri),
                self._settings.eta_model_version,
                eta_cache,
            )
            artifact = joblib.load(eta_path)
            self.eta_model_version = str(eta_manifest["model_version"])
            self.eta_model_source = "s3"
            self.eta_manifest = eta_manifest
            return artifact

        if self._settings.eta_model_path is not None:
            local_eta = self._settings.eta_model_path
            if local_eta.exists():
                logger.info("Loading ETA model from local path %s", local_eta)
                artifact = joblib.load(local_eta)
                self.eta_model_version = self._settings.eta_model_version
                self.eta_model_source = "local"
                return artifact
            if allow_missing:
                logger.warning("Configured ETA model path not found: %s", local_eta)
                self.eta_model_version = "unloaded"
                self.eta_model_source = "none"
                return None
            raise FileNotFoundError(f"ETA model file not found: {local_eta}")

        return None

    @staticmethod
    def _build_feature_frame(features: EngineeredFeatures) -> pd.DataFrame:
        return pd.DataFrame([features.to_dict()], columns=FEATURE_COLUMNS)

    @staticmethod
    def _score_point_artifact(artifact: Any, frame: pd.DataFrame) -> float:
        if (
            isinstance(artifact, dict)
            and artifact.get("artifact_format") == "taxi_fare_serving_v1"
        ):
            cols = artifact["feature_columns"]
            x_mat = np.asarray(
                artifact["preprocessor"].transform(frame[cols]),
                dtype=np.float32,
            )
            raw = float(artifact["model"].predict(x_mat)[0])
            if artifact.get("use_log1p", False):
                smear = float(artifact.get("smearing_factor", 1.0))
                raw = smear * float(np.exp(np.clip(raw, -5.0, 8.0))) - 1.0
            min_floor = float(artifact.get("min_fare", 2.50))
            result = max(min_floor, raw)
        else:
            result = float(artifact.predict(frame)[0])

        if not np.isfinite(result):
            raise ValueError(f"Model produced non-finite prediction: {result!r}")
        return result

    @staticmethod
    def _score_quantile_artifact(
        artifact: dict[str, Any],
        frame: pd.DataFrame,
    ) -> tuple[float, float, float]:
        cols = artifact["feature_columns"]
        x_mat = np.asarray(
            artifact["preprocessor"].transform(frame[cols]),
            dtype=np.float32,
        )
        q10 = float(artifact["model_p10"].predict(x_mat)[0])
        q90 = float(artifact["model_p90"].predict(x_mat)[0])
        q_hat = float(artifact["q_hat"])
        min_fare = float(artifact.get("min_fare", 2.50))
        lo = max(min_fare, q10 - q_hat)
        hi = max(lo, q90 + q_hat)
        if not (np.isfinite(lo) and np.isfinite(hi)):
            raise ValueError(
                f"Quantile model produced non-finite interval: lo={lo!r}, hi={hi!r}"
            )
        confidence = float(artifact.get("confidence_level", 0.80))
        return lo, hi, confidence

    def predict(self, features: EngineeredFeatures) -> float:
        """Predict fare amount (USD) using the cached in-memory artifact."""
        if self._artifact is None:
            raise RuntimeError("No fare prediction model is loaded.")
        return self._score_point_artifact(
            self._artifact, self._build_feature_frame(features)
        )

    def predict_fare_interval(
        self, features: EngineeredFeatures
    ) -> tuple[float, float, float] | None:
        """Predict conformalized (fare_low, fare_high, confidence_level) if loaded."""
        if self._quantiles_artifact is None:
            return None
        return self._score_quantile_artifact(
            self._quantiles_artifact, self._build_feature_frame(features)
        )

    def predict_eta(self, features: EngineeredFeatures) -> float | None:
        """Predict trip duration in minutes (ETA) if the ETA model is loaded."""
        if self._eta_artifact is None:
            return None
        return self._score_point_artifact(
            self._eta_artifact, self._build_feature_frame(features)
        )

    def predict_all(self, features: EngineeredFeatures) -> PredictionOutput:
        """Score fare, optional CQR interval, and optional ETA from one DataFrame."""
        if self._artifact is None:
            raise RuntimeError("No fare prediction model is loaded.")

        frame = self._build_feature_frame(features)
        predicted_fare = self._score_point_artifact(self._artifact, frame)

        fare_low: float | None = None
        fare_high: float | None = None
        confidence_level: float | None = None
        if self._quantiles_artifact is not None:
            fare_low, fare_high, confidence_level = self._score_quantile_artifact(
                self._quantiles_artifact, frame
            )

        predicted_duration_minutes: float | None = None
        if self._eta_artifact is not None:
            predicted_duration_minutes = self._score_point_artifact(
                self._eta_artifact, frame
            )

        return PredictionOutput(
            predicted_fare=predicted_fare,
            fare_low=fare_low,
            fare_high=fare_high,
            confidence_level=confidence_level,
            predicted_duration_minutes=predicted_duration_minutes,
        )
