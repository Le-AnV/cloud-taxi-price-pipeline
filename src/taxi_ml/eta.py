"""ETA (trip duration_minutes) benchmark, CQR quantiles & optional S3 publishing."""

from __future__ import annotations

import gc
import json
import tempfile
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from taxi_features.schema import ALL_FEATURE_COLUMNS, FEATURE_CONTRACT_VERSION
from taxi_ml.evaluation import (
    quantile_metrics,
    regression_metrics,
    segment_evaluation,
)
from taxi_ml.modeling import (
    FareModelArtifact,
    fit_lgbm_point,
    fit_lgbm_quantiles_cqr,
    fit_xgb_log1p,
)
from taxi_ml.preprocessing import assert_no_feature_leakage
from taxi_ml.registry import publish_model_version
from taxi_ml.tracking import log_extension_run_to_mlflow, resolve_git_commit_sha

MIN_ETA_MINUTES = 0.5


def heuristic_eta_minutes(df: pd.DataFrame) -> np.ndarray:
    """Regime-based NYC taxi speed heuristic baseline (minutes)."""
    rush = df["is_rush_hour_window"].to_numpy() == 1
    night = df["is_night_hours"].to_numpy() == 1
    speed_mph = np.where(rush, 10.0, np.where(night, 16.0, 12.0))
    dist = df["trip_distance_miles"].to_numpy(dtype=np.float64)
    return np.clip((dist / speed_mph) * 60.0, 1.0, 180.0)


def _flatten_eta_metrics(report: dict[str, Any]) -> dict[str, float]:
    metrics: dict[str, float] = {}
    champion = str(report.get("champion_model", ""))
    models = report.get("models") or {}
    if champion in models:
        for split in ("val", "test_clean", "test_full_valid"):
            for k, v in (models[champion].get(split) or {}).items():
                metrics[f"champion_{split}_{k}"] = float(v)
    for model_name, split_map in models.items():
        val_rmse = (split_map.get("val") or {}).get("rmse")
        if val_rmse is not None:
            metrics[f"{model_name}_val_rmse"] = float(val_rmse)
        tc_rmse = (split_map.get("test_clean") or {}).get("rmse")
        if tc_rmse is not None:
            metrics[f"{model_name}_test_clean_rmse"] = float(tc_rmse)
    cqr = report.get("quantile_cqr") or {}
    if "cqr_q_hat_minutes" in cqr:
        metrics["cqr_q_hat_minutes"] = float(cqr["cqr_q_hat_minutes"])
    for k in ("coverage_80", "median_interval_width", "crossing_rate"):
        val = (cqr.get("test_clean_cqr") or {}).get(k)
        if val is not None:
            metrics[f"cqr_test_clean_{k}"] = float(val)
    return metrics


def run_eta_benchmark(
    dataset_dir: str,
    output_dir: str | Path,
    *,
    random_state: int = 42,
    max_train_rows: int | None = None,
    n_estimators: int = 800,
    enable_mlflow: bool = False,
    mlflow_tracking_uri: str | None = None,
    mlflow_s3_prefix: str | None = None,
    mlflow_experiment: str = "nyc-taxi-eta-prediction",
    git_commit_sha: str | None = None,
    registry_uri: str | None = None,
    model_version: str = "v1",
) -> dict[str, Any]:
    """Train and benchmark ETA (duration_minutes) models with CQR intervals."""
    from taxi_ml.train import _load_split, _resolve_dataset_dir, _upload_dir_to_s3

    feature_cols = list(ALL_FEATURE_COLUMNS)
    assert_no_feature_leakage(feature_cols)

    with tempfile.TemporaryDirectory() as td:
        root = _resolve_dataset_dir(dataset_dir, Path(td))
        metadata: dict[str, Any] = {}
        meta_path = root / "_metadata.json"
        if meta_path.exists():
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))

        train_df = _load_split(root, "train")
        val_df = _load_split(root, "val")
        test_clean_df = _load_split(root, "test_clean")
        test_full_df = _load_split(root, "test_full_valid")

    for name, frame in (
        ("train", train_df),
        ("val", val_df),
        ("test_clean", test_clean_df),
        ("test_full_valid", test_full_df),
    ):
        if "duration_minutes" not in frame.columns:
            raise ValueError(
                f"Split {name!r} missing 'duration_minutes' target column. "
                "Re-run taxi-dev-ml-prepare first."
            )

    if max_train_rows is not None and len(train_df) > max_train_rows:
        train_df = train_df.sample(
            n=max_train_rows, random_state=random_state
        ).reset_index(drop=True)

    y_train = np.maximum(
        MIN_ETA_MINUTES, train_df["duration_minutes"].to_numpy(dtype=np.float64)
    )
    y_val = np.maximum(
        MIN_ETA_MINUTES, val_df["duration_minutes"].to_numpy(dtype=np.float64)
    )
    y_test_clean = np.maximum(
        MIN_ETA_MINUTES, test_clean_df["duration_minutes"].to_numpy(dtype=np.float64)
    )
    y_test_full = np.maximum(
        MIN_ETA_MINUTES, test_full_df["duration_minutes"].to_numpy(dtype=np.float64)
    )

    def _eval_preds(
        val_pred: np.ndarray,
        tc_pred: np.ndarray,
        tf_pred: np.ndarray,
    ) -> dict[str, dict[str, float]]:
        return {
            "val": regression_metrics(y_val, val_pred),
            "test_clean": regression_metrics(y_test_clean, tc_pred),
            "test_full_valid": regression_metrics(y_test_full, tf_pred),
        }

    model_results: dict[str, dict[str, dict[str, float]]] = {}
    artifacts: dict[str, FareModelArtifact] = {}

    model_results["heuristic_speed_eta"] = _eval_preds(
        heuristic_eta_minutes(val_df),
        heuristic_eta_minutes(test_clean_df),
        heuristic_eta_minutes(test_full_df),
    )

    lgbm_l2 = fit_lgbm_point(
        train_df,
        y_train,
        val_df,
        y_val,
        feature_cols,
        name="lgbm_eta_log1p_l2",
        objective="regression",
        use_log1p=True,
        n_estimators=n_estimators,
        min_fare=MIN_ETA_MINUTES,
        random_state=random_state,
    )
    artifacts[lgbm_l2.name] = lgbm_l2
    model_results[lgbm_l2.name] = _eval_preds(
        lgbm_l2.predict(val_df),
        lgbm_l2.predict(test_clean_df),
        lgbm_l2.predict(test_full_df),
    )

    lgbm_huber = fit_lgbm_point(
        train_df,
        y_train,
        val_df,
        y_val,
        feature_cols,
        name="lgbm_eta_huber",
        objective="huber",
        use_log1p=False,
        alpha=3.0,
        n_estimators=n_estimators,
        min_fare=MIN_ETA_MINUTES,
        random_state=random_state,
    )
    artifacts[lgbm_huber.name] = lgbm_huber
    model_results[lgbm_huber.name] = _eval_preds(
        lgbm_huber.predict(val_df),
        lgbm_huber.predict(test_clean_df),
        lgbm_huber.predict(test_full_df),
    )

    xgb_art = fit_xgb_log1p(
        train_df,
        y_train,
        val_df,
        y_val,
        feature_cols,
        n_estimators=n_estimators,
        min_fare=MIN_ETA_MINUTES,
        random_state=random_state,
    )
    xgb_art.name = "xgb_eta_hist_log1p"
    artifacts[xgb_art.name] = xgb_art
    model_results[xgb_art.name] = _eval_preds(
        xgb_art.predict(val_df),
        xgb_art.predict(test_clean_df),
        xgb_art.predict(test_full_df),
    )

    champion_name = min(artifacts.keys(), key=lambda k: model_results[k]["val"]["rmse"])
    champion = artifacts[champion_name]
    gc.collect()

    segments = {
        "champion_test_clean": segment_evaluation(
            test_clean_df, y_test_clean, champion.predict(test_clean_df)
        ),
        "champion_test_full_valid": segment_evaluation(
            test_full_df, y_test_full, champion.predict(test_full_df)
        ),
        "heuristic_test_clean": segment_evaluation(
            test_clean_df, y_test_clean, heuristic_eta_minutes(test_clean_df)
        ),
    }

    quantile_bundle = fit_lgbm_quantiles_cqr(
        train_df,
        y_train,
        val_df,
        y_val,
        feature_cols,
        n_estimators=min(400, n_estimators),
        min_fare=MIN_ETA_MINUTES,
        random_state=random_state,
    )
    raw_tc = quantile_bundle.predict_raw(test_clean_df)
    cal_tc = quantile_bundle.predict_calibrated(test_clean_df)
    raw_tf = quantile_bundle.predict_raw(test_full_df)
    cal_tf = quantile_bundle.predict_calibrated(test_full_df)

    report: dict[str, Any] = {
        "target_name": "duration_minutes",
        "target_unit": "minutes",
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "feature_count": len(feature_cols),
        "mart_iceberg_snapshot_id": metadata.get("mart_iceberg_snapshot_id", "unknown"),
        "rows": {
            "train": len(train_df),
            "val": len(val_df),
            "test_clean": len(test_clean_df),
            "test_full_valid": len(test_full_df),
        },
        "models": model_results,
        "champion_model": champion_name,
        "champion_selection_criterion": "lowest val.rmse (no test peeking)",
        "segment_evaluation": segments,
        "quantile_cqr": {
            "cqr_q_hat_minutes": round(quantile_bundle.q_hat, 6),
            "test_clean_raw": quantile_metrics(y_test_clean, *raw_tc),
            "test_clean_cqr": quantile_metrics(y_test_clean, *cal_tc),
            "test_full_valid_raw": quantile_metrics(y_test_full, *raw_tf),
            "test_full_valid_cqr": quantile_metrics(y_test_full, *cal_tf),
        },
    }

    def _persist(local_out: Path) -> None:
        report_path = local_out / "eta_report.json"
        champ_path = local_out / "eta_champion_model.joblib"
        quant_path = local_out / "eta_quantile_models.joblib"
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
        )
        joblib.dump(champion, champ_path)
        joblib.dump(quantile_bundle, quant_path)
        if enable_mlflow:
            sha = resolve_git_commit_sha(git_commit_sha)
            run_id = log_extension_run_to_mlflow(
                metrics=_flatten_eta_metrics(report),
                params={
                    "target": "duration_minutes",
                    "feature_count": len(feature_cols),
                    "train_rows": len(train_df),
                    "val_rows": len(val_df),
                    "test_clean_rows": len(test_clean_df),
                    "n_estimators": n_estimators,
                },
                tags={
                    "feature_contract_version": FEATURE_CONTRACT_VERSION,
                    "iceberg_snapshot_id": str(report["mart_iceberg_snapshot_id"]),
                    "champion_model": champion_name,
                    "phase": "7-task-1",
                },
                artifact_paths=[report_path, champ_path, quant_path],
                tracking_uri=mlflow_tracking_uri,
                mlflow_s3_prefix=mlflow_s3_prefix,
                experiment_name=mlflow_experiment,
                git_commit_sha=sha,
                run_name=f"eta-{champion_name}",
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

    if registry_uri:
        manifest = publish_model_version(
            benchmark_dir=out_str,
            registry_uri=registry_uri,
            model_version=model_version,
            model_name="nyc-taxi-eta-lgbm",
            report_filename="eta_report.json",
            artifact_filename="eta_champion_model.joblib",
            target_name="duration_minutes",
        )
        report["registry_manifest"] = manifest

    return report
