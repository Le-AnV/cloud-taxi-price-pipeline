"""Fare anomaly detection: champion residual z-score + multivariate Isolation Forest."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from taxi_ml.tracking import log_extension_run_to_mlflow, resolve_git_commit_sha

IFOREST_FEATURES: tuple[str, ...] = (
    "fare_amount",
    "trip_distance_miles",
    "duration_minutes",
    "haversine_dist",
    "detour_ratio",
    "fare_per_mile",
    "avg_speed_mph",
)

ANOMALY_OUTPUT_COLUMNS: tuple[str, ...] = (
    "trip_id",
    "pickup_datetime_str",
    "year_month",
    "pickup_hour",
    "weekday",
    "vendor_name",
    "rate_code_name",
    "distance_bucket",
    "pickup_latitude",
    "pickup_longitude",
    "dropoff_latitude",
    "dropoff_longitude",
    "trip_distance_miles",
    "duration_minutes",
    "fare_amount",
    "predicted_fare_amount",
    "fare_residual",
    "abs_fare_residual",
    "residual_zscore",
    "isolation_score",
    "is_residual_anomaly",
    "is_iforest_anomaly",
    "anomaly_type",
    "severity",
    "scored_at_str",
)


def predict_fare_from_loaded_artifact(loaded_obj: Any, df: pd.DataFrame) -> np.ndarray:
    """Predict USD fare from either FareModelArtifact or taxi_fare_serving_v1 dict."""
    if isinstance(loaded_obj, dict) and loaded_obj.get("artifact_format") == (
        "taxi_fare_serving_v1"
    ):
        cols = list(loaded_obj["feature_columns"])
        x_mat = np.asarray(
            loaded_obj["preprocessor"].transform(df[cols]), dtype=np.float32
        )
        preds = np.asarray(loaded_obj["model"].predict(x_mat), dtype=np.float64)
        if loaded_obj.get("use_log1p", False):
            smear = float(loaded_obj.get("smearing_factor", 1.0))
            preds = smear * np.exp(np.clip(preds, -5.0, 8.0)) - 1.0
        min_fare = float(loaded_obj.get("min_fare", 2.50))
        return np.maximum(min_fare, preds)
    if hasattr(loaded_obj, "predict"):
        return np.asarray(loaded_obj.predict(df), dtype=np.float64)
    raise TypeError(f"Unsupported fare model artifact type: {type(loaded_obj)!r}")


def _build_iforest_matrix(df: pd.DataFrame) -> np.ndarray:
    dist = np.maximum(df["trip_distance_miles"].to_numpy(dtype=np.float64), 0.01)
    dur = np.maximum(df["duration_minutes"].to_numpy(dtype=np.float64), 0.1)
    fare = df["fare_amount"].to_numpy(dtype=np.float64)
    hav = df["haversine_dist"].to_numpy(dtype=np.float64)
    detour = df["detour_ratio"].to_numpy(dtype=np.float64)
    fare_per_mile = np.clip(fare / dist, 0.0, 200.0)
    avg_speed_mph = np.clip(dist / (dur / 60.0), 0.0, 150.0)
    return np.column_stack([fare, dist, dur, hav, detour, fare_per_mile, avg_speed_mph])


@dataclass
class FareAnomalyDetector:
    """Fitted robust residual baseline (per rate code) + IsolationForest detector."""

    rate_code_stats: dict[str, tuple[float, float]]
    global_stats: tuple[float, float]
    scaler: StandardScaler
    iforest: IsolationForest
    contamination: float


def fit_anomaly_detector(
    train_clean_df: pd.DataFrame,
    y_pred_train: np.ndarray,
    *,
    contamination: float = 0.01,
    max_iforest_rows: int = 300_000,
    random_state: int = 42,
) -> FareAnomalyDetector:
    """Fit robust residual median/MAD per rate code and IsolationForest on train."""
    y_true = train_clean_df["fare_amount"].to_numpy(dtype=np.float64)
    residuals = y_true - np.asarray(y_pred_train, dtype=np.float64)

    def _robust_stats(arr: np.ndarray) -> tuple[float, float]:
        med = float(np.median(arr))
        mad = float(np.median(np.abs(arr - med)))
        scale = max(1.4826 * mad, 0.50)
        return med, scale

    global_stats = _robust_stats(residuals)
    rate_code_stats: dict[str, tuple[float, float]] = {}
    rate_series = train_clean_df["rate_code_name"].astype(str)
    for rc in sorted(rate_series.unique()):
        mask = (rate_series == rc).to_numpy()
        if np.sum(mask) >= 50:
            rate_code_stats[rc] = _robust_stats(residuals[mask])

    x_all = _build_iforest_matrix(train_clean_df)
    if len(x_all) > max_iforest_rows:
        rng = np.random.default_rng(random_state)
        idx = rng.choice(len(x_all), size=max_iforest_rows, replace=False)
        x_fit = x_all[idx]
    else:
        x_fit = x_all

    scaler = StandardScaler()
    x_scaled = scaler.fit_transform(x_fit)
    iforest = IsolationForest(
        n_estimators=200,
        max_samples=min(256, len(x_scaled)),
        contamination=contamination,
        random_state=random_state,
        n_jobs=-1,
    )
    iforest.fit(x_scaled)

    return FareAnomalyDetector(
        rate_code_stats=rate_code_stats,
        global_stats=global_stats,
        scaler=scaler,
        iforest=iforest,
        contamination=contamination,
    )


def score_fare_anomalies(
    df: pd.DataFrame,
    fare_model: Any,
    detector: FareAnomalyDetector,
    *,
    zscore_threshold: float = 3.5,
    min_abs_residual: float = 5.0,
    scored_at_str: str | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Score trips and return flagged anomaly rows plus aggregate statistics."""
    scored_ts = scored_at_str or datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    y_true = df["fare_amount"].to_numpy(dtype=np.float64)
    y_pred = predict_fare_from_loaded_artifact(fare_model, df)
    residuals = y_true - y_pred
    abs_res = np.abs(residuals)

    rate_names = df["rate_code_name"].astype(str).to_numpy()
    g_med, g_scale = detector.global_stats
    med_arr = np.full(len(df), g_med, dtype=np.float64)
    scale_arr = np.full(len(df), g_scale, dtype=np.float64)
    for rc, (rc_med, rc_scale) in detector.rate_code_stats.items():
        mask = rate_names == rc
        if np.any(mask):
            med_arr[mask] = rc_med
            scale_arr[mask] = rc_scale
    zscores = (residuals - med_arr) / scale_arr

    x_scaled = detector.scaler.transform(_build_iforest_matrix(df))
    iforest_preds = detector.iforest.predict(x_scaled)
    iso_scores = -detector.iforest.decision_function(x_scaled)

    is_res_anom = (np.abs(zscores) >= zscore_threshold) & (abs_res >= min_abs_residual)
    is_iso_anom = iforest_preds == -1
    keep = is_res_anom | is_iso_anom

    flagged_indices = np.flatnonzero(keep)
    if len(flagged_indices) == 0:
        empty_df = pd.DataFrame(columns=list(ANOMALY_OUTPUT_COLUMNS))
        return empty_df, {
            "rows_scored": len(df),
            "rows_flagged": 0,
            "anomaly_rate": 0.0,
        }

    sub = df.iloc[flagged_indices].copy()
    sub_res = residuals[flagged_indices]
    sub_abs = abs_res[flagged_indices]
    sub_z = zscores[flagged_indices]
    sub_iso = iso_scores[flagged_indices]
    sub_rflag = is_res_anom[flagged_indices]
    sub_iflag = is_iso_anom[flagged_indices]

    anom_type = np.where(
        sub_rflag & sub_iflag,
        "BOTH_RESIDUAL_AND_IFOREST",
        np.where(
            sub_rflag & (sub_res > 0),
            "OVERCHARGE_RESIDUAL",
            np.where(
                sub_rflag & (sub_res < 0),
                "UNDERCHARGE_RESIDUAL",
                "MULTIVARIATE_IFOREST",
            ),
        ),
    )
    severity = np.where(
        (sub_rflag & sub_iflag) | (np.abs(sub_z) >= 6.0),
        "HIGH",
        "MEDIUM",
    )

    dt_str = pd.to_datetime(sub["pickup_datetime"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    out_df = pd.DataFrame(
        {
            "trip_id": sub["trip_id"].astype(str).to_numpy(),
            "pickup_datetime_str": dt_str.to_numpy(),
            "year_month": sub["year_month"].astype(str).to_numpy(),
            "pickup_hour": sub["pickup_hour"].astype(np.int32).to_numpy(),
            "weekday": sub["weekday"].astype(str).to_numpy(),
            "vendor_name": sub["vendor_name"].astype(str).to_numpy(),
            "rate_code_name": sub["rate_code_name"].astype(str).to_numpy(),
            "distance_bucket": sub["distance_bucket"].astype(str).to_numpy(),
            "pickup_latitude": sub["pickup_latitude"].astype(np.float64).to_numpy(),
            "pickup_longitude": sub["pickup_longitude"].astype(np.float64).to_numpy(),
            "dropoff_latitude": sub["dropoff_latitude"].astype(np.float64).to_numpy(),
            "dropoff_longitude": sub["dropoff_longitude"].astype(np.float64).to_numpy(),
            "trip_distance_miles": sub["trip_distance_miles"]
            .astype(np.float64)
            .to_numpy(),
            "duration_minutes": sub["duration_minutes"].astype(np.float64).to_numpy(),
            "fare_amount": sub["fare_amount"].astype(np.float64).to_numpy(),
            "predicted_fare_amount": np.round(y_pred[flagged_indices], 4),
            "fare_residual": np.round(sub_res, 4),
            "abs_fare_residual": np.round(sub_abs, 4),
            "residual_zscore": np.round(sub_z, 4),
            "isolation_score": np.round(sub_iso, 6),
            "is_residual_anomaly": sub_rflag.astype(bool),
            "is_iforest_anomaly": sub_iflag.astype(bool),
            "anomaly_type": anom_type,
            "severity": severity,
            "scored_at_str": np.full(len(sub), scored_ts, dtype=object),
        }
    )

    stats = {
        "rows_scored": len(df),
        "rows_flagged": len(out_df),
        "anomaly_rate": round(float(len(out_df)) / max(len(df), 1), 6),
    }
    return out_df, stats


def _load_model_from_uri(model_uri: str) -> Any:
    if model_uri.startswith("s3://"):
        import boto3

        parsed = urlparse(model_uri)
        with tempfile.TemporaryDirectory() as td:
            local_path = Path(td) / "model.joblib"
            boto3.client("s3").download_file(
                parsed.netloc, parsed.path.lstrip("/"), str(local_path)
            )
            return joblib.load(local_path)
    return joblib.load(model_uri)


def _write_parquet_to_uri(df: pd.DataFrame, target_uri: str) -> None:
    if target_uri.startswith("s3://"):
        import boto3

        parsed = urlparse(target_uri)
        with tempfile.TemporaryDirectory() as td:
            local_path = Path(td) / "anomalies.parquet"
            df.to_parquet(local_path, index=False, compression="snappy")
            boto3.client("s3").upload_file(
                str(local_path),
                parsed.netloc,
                parsed.path.lstrip("/"),
                ExtraArgs={"ServerSideEncryption": "AES256"},
            )
    else:
        path = Path(target_uri)
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(path, index=False, compression="snappy")


def run_fare_anomaly_scoring(
    dataset_dir: str,
    fare_model_uri: str,
    output_dir: str | Path,
    staging_parquet_uri: str,
    *,
    contamination: float = 0.01,
    zscore_threshold: float = 3.5,
    min_abs_residual: float = 5.0,
    max_iforest_rows: int = 300_000,
    max_score_rows_per_split: int = 500_000,
    random_state: int = 42,
    enable_mlflow: bool = False,
    mlflow_tracking_uri: str | None = None,
    mlflow_s3_prefix: str | None = None,
    mlflow_experiment: str = "nyc-taxi-fare-anomaly",
    git_commit_sha: str | None = None,
) -> dict[str, Any]:
    """Fit anomaly detector on train, score splits & write staging Parquet + report."""
    from taxi_ml.train import _load_split, _resolve_dataset_dir, _upload_dir_to_s3

    fare_model = _load_model_from_uri(fare_model_uri)

    with tempfile.TemporaryDirectory() as td:
        root = _resolve_dataset_dir(dataset_dir, Path(td))
        metadata: dict[str, Any] = {}
        meta_path = root / "_metadata.json"
        if meta_path.exists():
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))

        train_df = _load_split(root, "train")
        val_df = _load_split(root, "val")
        test_full_df = _load_split(root, "test_full_valid")

    fit_df = (
        train_df.sample(n=max_iforest_rows, random_state=random_state).reset_index(
            drop=True
        )
        if len(train_df) > max_iforest_rows
        else train_df
    )
    y_pred_fit = predict_fare_from_loaded_artifact(fare_model, fit_df)
    detector = fit_anomaly_detector(
        fit_df,
        y_pred_fit,
        contamination=contamination,
        max_iforest_rows=max_iforest_rows,
        random_state=random_state,
    )

    scored_at_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    flagged_parts: list[pd.DataFrame] = []
    split_stats: dict[str, Any] = {}

    for split_name, frame in (
        ("train", train_df),
        ("val", val_df),
        ("test_full_valid", test_full_df),
    ):
        work = (
            frame.sample(
                n=max_score_rows_per_split, random_state=random_state
            ).reset_index(drop=True)
            if len(frame) > max_score_rows_per_split
            else frame
        )
        flagged, stats = score_fare_anomalies(
            work,
            fare_model,
            detector,
            zscore_threshold=zscore_threshold,
            min_abs_residual=min_abs_residual,
            scored_at_str=scored_at_str,
        )
        split_stats[split_name] = stats
        if len(flagged) > 0:
            flagged_parts.append(flagged)

    combined = (
        pd.concat(flagged_parts, ignore_index=True).drop_duplicates(subset=["trip_id"])
        if flagged_parts
        else pd.DataFrame(columns=list(ANOMALY_OUTPUT_COLUMNS))
    )
    _write_parquet_to_uri(combined, staging_parquet_uri)

    total_scored = sum(s["rows_scored"] for s in split_stats.values())
    by_month = (
        combined.groupby("year_month").size().to_dict() if len(combined) > 0 else {}
    )
    by_type = (
        combined.groupby("anomaly_type").size().to_dict() if len(combined) > 0 else {}
    )
    by_severity = (
        combined.groupby("severity").size().to_dict() if len(combined) > 0 else {}
    )
    by_rate_code = (
        combined.groupby("rate_code_name").size().to_dict() if len(combined) > 0 else {}
    )

    report: dict[str, Any] = {
        "scored_at": scored_at_str,
        "fare_model_uri": fare_model_uri,
        "staging_parquet_uri": staging_parquet_uri,
        "mart_iceberg_snapshot_id": metadata.get("mart_iceberg_snapshot_id", "unknown"),
        "parameters": {
            "contamination": contamination,
            "zscore_threshold": zscore_threshold,
            "min_abs_residual": min_abs_residual,
        },
        "total_scored": int(total_scored),
        "total_flagged": len(combined),
        "overall_anomaly_rate": round(float(len(combined)) / max(total_scored, 1), 6),
        "split_stats": split_stats,
        "by_year_month": {str(k): int(v) for k, v in sorted(by_month.items())},
        "by_anomaly_type": {str(k): int(v) for k, v in sorted(by_type.items())},
        "by_severity": {str(k): int(v) for k, v in sorted(by_severity.items())},
        "by_rate_code": {str(k): int(v) for k, v in sorted(by_rate_code.items())},
    }

    def _persist(local_out: Path) -> None:
        report_path = local_out / "anomaly_report.json"
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
        )
        if enable_mlflow:
            sha = resolve_git_commit_sha(git_commit_sha)
            run_id = log_extension_run_to_mlflow(
                metrics={
                    "total_scored": float(total_scored),
                    "total_flagged": float(len(combined)),
                    "overall_anomaly_rate": float(report["overall_anomaly_rate"]),
                    "high_severity_count": float(by_severity.get("HIGH", 0)),
                    "medium_severity_count": float(by_severity.get("MEDIUM", 0)),
                },
                params=report["parameters"],
                tags={
                    "iceberg_snapshot_id": str(report["mart_iceberg_snapshot_id"]),
                    "fare_model_uri": fare_model_uri,
                    "phase": "7-task-1",
                },
                artifact_paths=[report_path],
                tracking_uri=mlflow_tracking_uri,
                mlflow_s3_prefix=mlflow_s3_prefix,
                experiment_name=mlflow_experiment,
                git_commit_sha=sha,
                run_name="fare-anomaly-scoring",
            )
            report["mlflow_run_id"] = run_id
            report["git_commit_sha"] = sha
            report_path.write_text(
                json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
            )

    out_str = str(output_dir)
    if out_str.startswith("s3://"):
        with tempfile.TemporaryDirectory() as out_td:
            local_out = Path(out_td)
            _persist(local_out)
            _upload_dir_to_s3(local_out, out_str)
    else:
        local_out = Path(out_str)
        local_out.mkdir(parents=True, exist_ok=True)
        _persist(local_out)

    return report
