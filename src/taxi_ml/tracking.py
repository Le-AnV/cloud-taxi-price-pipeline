"""Serverless MLflow tracking backed by S3 mlruns & artifact store (zero idle cost)."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import math
import os
import platform
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def resolve_git_commit_sha(explicit_sha: str | None = None) -> str:
    """Resolve current git commit SHA from argument, env, or git CLI."""
    if explicit_sha:
        return explicit_sha.strip()
    env_sha = os.environ.get("GIT_COMMIT_SHA", "").strip()
    if env_sha:
        return env_sha
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip() or "unknown"
    except Exception:
        return "unknown"


def _pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def _safe_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def flatten_report_metrics(report: dict[str, Any]) -> dict[str, float]:
    """Flatten benchmark_report.json into finite numeric MLflow metric keys."""
    metrics: dict[str, float] = {}

    def _put(key: str, val: Any) -> None:
        num = _safe_float(val)
        if num is not None:
            metrics[key] = num

    champion = str(report.get("champion_model", ""))
    models = report.get("models") or {}

    if champion and champion in models:
        for split_name in ("val", "test_clean", "test_full_valid"):
            split_m = models[champion].get(split_name) or {}
            for k in ("rmse", "mae", "r2", "wape", "median_ae", "p95_ae"):
                _put(f"champion_{split_name}_{k}", split_m.get(k))

    for model_name, split_map in models.items():
        _put(f"{model_name}_val_rmse", (split_map.get("val") or {}).get("rmse"))
        tc = split_map.get("test_clean") or {}
        for k in ("rmse", "mae", "r2"):
            _put(f"{model_name}_test_clean_{k}", tc.get(k))

    for grp_name, grp_m in (report.get("feature_group_ablation_val") or {}).items():
        for k in ("rmse", "mae", "r2"):
            _put(f"ablation_{grp_name}_val_{k}", grp_m.get(k))

    for w_name, w_m in (report.get("year_2015_weight_ablation_val") or {}).items():
        for k in ("rmse", "mae"):
            _put(f"ablation_{w_name}_val_{k}", w_m.get(k))

    seg_tc = (report.get("segment_evaluation") or {}).get("champion_test_clean") or {}
    by_rate = seg_tc.get("by_rate_code") or {}
    _put(
        "seg_standard_rate_rmse",
        (by_rate.get("Standard Rate") or {}).get("rmse"),
    )
    _put(
        "seg_standard_rate_mae",
        (by_rate.get("Standard Rate") or {}).get("mae"),
    )
    mvn = seg_tc.get("metered_vs_negotiated") or {}
    _put(
        "seg_metered_rmse",
        (mvn.get("metered_or_flat_rate") or {}).get("rmse"),
    )
    _put(
        "seg_negotiated_rmse",
        (mvn.get("negotiated_fare") or {}).get("rmse"),
    )
    time_reg = seg_tc.get("by_time_regime") or {}
    _put("seg_rush_hour_mae", (time_reg.get("rush_hour") or {}).get("mae"))
    _put("seg_night_mae", (time_reg.get("night") or {}).get("mae"))

    cqr = report.get("quantile_cqr") or {}
    _put("cqr_q_hat_usd", cqr.get("cqr_q_hat_usd"))
    tc_cqr = cqr.get("test_clean_cqr") or {}
    for k in ("coverage_80", "median_interval_width", "crossing_rate"):
        _put(f"cqr_test_clean_{k}", tc_cqr.get(k))
    tf_cqr = cqr.get("test_full_valid_cqr") or {}
    _put("cqr_test_full_coverage_80", tf_cqr.get("coverage_80"))

    return metrics


def _sync_s3_to_local(s3_uri: str, local_dir: Path) -> None:
    import boto3

    parsed = urlparse(s3_uri)
    bucket = parsed.netloc
    prefix = parsed.path.lstrip("/").rstrip("/") + "/"
    s3 = boto3.client("s3")
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            rel = key[len(prefix) :]
            if not rel or rel.endswith("/"):
                continue
            target = local_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, key, str(target))


def _sync_local_to_s3(local_dir: Path, s3_uri: str) -> None:
    import boto3

    parsed = urlparse(s3_uri)
    bucket = parsed.netloc
    prefix = parsed.path.lstrip("/").rstrip("/")
    s3 = boto3.client("s3")
    for file_path in sorted(local_dir.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(local_dir).as_posix()
        key = f"{prefix}/{rel}" if prefix else rel
        s3.upload_file(
            str(file_path),
            bucket,
            key,
            ExtraArgs={"ServerSideEncryption": "AES256"},
        )


def log_benchmark_to_mlflow(
    report: dict[str, Any],
    artifact_paths: Sequence[Path],
    *,
    tracking_uri: str | None = None,
    mlflow_s3_prefix: str | None = None,
    experiment_name: str = "nyc-taxi-fare-prediction",
    git_commit_sha: str | None = None,
    run_name: str | None = None,
) -> str:
    """Log benchmark report, params, metrics, lineage tags & artifacts to MLflow."""
    import mlflow

    commit_sha = resolve_git_commit_sha(git_commit_sha)
    s3_prefix = mlflow_s3_prefix.rstrip("/") if mlflow_s3_prefix else None
    artifact_location = f"{s3_prefix}/artifacts" if s3_prefix else None

    def _run_with_uri(uri: str) -> str:
        mlflow.set_tracking_uri(uri)
        client = mlflow.MlflowClient(tracking_uri=uri)
        exp = client.get_experiment_by_name(experiment_name)
        if exp is None:
            exp_id = client.create_experiment(
                name=experiment_name,
                artifact_location=artifact_location,
            )
        else:
            exp_id = exp.experiment_id

        with mlflow.start_run(experiment_id=exp_id, run_name=run_name) as run:
            rows = report.get("rows") or {}
            mlflow.log_params(
                {
                    "feature_count": report.get("feature_count", 0),
                    "selected_2015_weight": report.get("selected_2015_weight", 1.0),
                    "train_pool_rows": rows.get("train_pool", 0),
                    "train_used_rows": rows.get("train_used", 0),
                    "val_rows": rows.get("val", 0),
                    "test_clean_rows": rows.get("test_clean", 0),
                    "test_full_valid_rows": rows.get("test_full_valid", 0),
                    "champion_selection_criterion": report.get(
                        "champion_selection_criterion", "lowest val.rmse"
                    ),
                }
            )
            mlflow.set_tags(
                {
                    "feature_contract_version": str(
                        report.get("feature_contract_version", "unknown")
                    ),
                    "iceberg_snapshot_id": str(
                        report.get("mart_iceberg_snapshot_id", "unknown")
                    ),
                    "mart_table": "glue_catalog.taxi_gold.mart_ml_trip_features",
                    "git_commit_sha": commit_sha,
                    "champion_model": str(report.get("champion_model", "unknown")),
                    "python_version": platform.python_version(),
                    "scikit_learn_version": _pkg_version("scikit-learn"),
                    "lightgbm_version": _pkg_version("lightgbm"),
                    "xgboost_version": _pkg_version("xgboost"),
                }
            )
            flat_metrics = flatten_report_metrics(report)
            if flat_metrics:
                mlflow.log_metrics(flat_metrics)

            for path in artifact_paths:
                if path.exists():
                    mlflow.log_artifact(str(path))
            return str(run.info.run_id)

    if s3_prefix and not tracking_uri:
        mlruns_s3 = f"{s3_prefix}/mlruns"
        with tempfile.TemporaryDirectory() as td:
            local_mlruns = Path(td) / "mlruns"
            local_mlruns.mkdir(parents=True, exist_ok=True)
            _sync_s3_to_local(mlruns_s3, local_mlruns)
            run_id = _run_with_uri(local_mlruns.as_uri())
            _sync_local_to_s3(local_mlruns, mlruns_s3)
            return run_id

    if not tracking_uri:
        tracking_uri = Path("mlruns").resolve().as_uri()
    return _run_with_uri(tracking_uri)


def log_extension_run_to_mlflow(
    metrics: dict[str, float],
    params: dict[str, Any],
    tags: dict[str, str],
    artifact_paths: Sequence[Path],
    *,
    tracking_uri: str | None = None,
    mlflow_s3_prefix: str | None = None,
    experiment_name: str,
    git_commit_sha: str | None = None,
    run_name: str | None = None,
) -> str:
    """Log Phase 7 extension runs (ETA, demand, anomaly) to serverless S3 MLflow."""
    import mlflow

    commit_sha = resolve_git_commit_sha(git_commit_sha)
    s3_prefix = mlflow_s3_prefix.rstrip("/") if mlflow_s3_prefix else None
    artifact_location = f"{s3_prefix}/artifacts" if s3_prefix else None

    def _run_with_uri(uri: str) -> str:
        mlflow.set_tracking_uri(uri)
        client = mlflow.MlflowClient(tracking_uri=uri)
        exp = client.get_experiment_by_name(experiment_name)
        if exp is None:
            exp_id = client.create_experiment(
                name=experiment_name,
                artifact_location=artifact_location,
            )
        else:
            exp_id = exp.experiment_id

        with mlflow.start_run(experiment_id=exp_id, run_name=run_name) as run:
            if params:
                mlflow.log_params(params)
            merged_tags = {
                "git_commit_sha": commit_sha,
                "python_version": platform.python_version(),
                "scikit_learn_version": _pkg_version("scikit-learn"),
                "lightgbm_version": _pkg_version("lightgbm"),
                "xgboost_version": _pkg_version("xgboost"),
                **tags,
            }
            mlflow.set_tags(merged_tags)
            finite_metrics = {
                k: num
                for k, v in metrics.items()
                if (num := _safe_float(v)) is not None
            }
            if finite_metrics:
                mlflow.log_metrics(finite_metrics)
            for path in artifact_paths:
                if path.exists():
                    mlflow.log_artifact(str(path))
            return str(run.info.run_id)

    if s3_prefix and not tracking_uri:
        mlruns_s3 = f"{s3_prefix}/mlruns"
        with tempfile.TemporaryDirectory() as td:
            local_mlruns = Path(td) / "mlruns"
            local_mlruns.mkdir(parents=True, exist_ok=True)
            _sync_s3_to_local(mlruns_s3, local_mlruns)
            run_id = _run_with_uri(local_mlruns.as_uri())
            _sync_local_to_s3(local_mlruns, mlruns_s3)
            return run_id

    if not tracking_uri:
        tracking_uri = Path("mlruns").resolve().as_uri()
    return _run_with_uri(tracking_uri)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Log an existing benchmark directory (local or S3) to MLflow."
    )
    parser.add_argument(
        "--benchmark-dir",
        required=True,
        help="Local dir or S3 prefix with benchmark_report.json & .joblib artifacts.",
    )
    parser.add_argument("--mlflow-s3-prefix", default=None)
    parser.add_argument("--mlflow-tracking-uri", default=None)
    parser.add_argument("--experiment-name", default="nyc-taxi-fare-prediction")
    parser.add_argument("--git-commit-sha", default=None)
    parser.add_argument("--run-name", default=None)
    args = parser.parse_args(argv)

    commit_sha = resolve_git_commit_sha(args.git_commit_sha)
    bench_dir_str = args.benchmark_dir.rstrip("/")

    with tempfile.TemporaryDirectory() as td:
        if bench_dir_str.startswith("s3://"):
            local_dir = Path(td)
            _sync_s3_to_local(bench_dir_str, local_dir)
        else:
            local_dir = Path(bench_dir_str)

        report_path = local_dir / "benchmark_report.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        artifact_paths = [
            report_path,
            local_dir / "champion_model.joblib",
            local_dir / "quantile_models.joblib",
        ]
        run_id = log_benchmark_to_mlflow(
            report,
            artifact_paths,
            tracking_uri=args.mlflow_tracking_uri,
            mlflow_s3_prefix=args.mlflow_s3_prefix,
            experiment_name=args.experiment_name,
            git_commit_sha=commit_sha,
            run_name=args.run_name,
        )

        report["mlflow_run_id"] = run_id
        report["git_commit_sha"] = commit_sha
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
        )
        if bench_dir_str.startswith("s3://"):
            import boto3

            parsed = urlparse(f"{bench_dir_str}/benchmark_report.json")
            boto3.client("s3").upload_file(
                str(report_path),
                parsed.netloc,
                parsed.path.lstrip("/"),
                ExtraArgs={
                    "ServerSideEncryption": "AES256",
                    "ContentType": "application/json",
                },
            )

    summary = {
        "mlflow_run_id": run_id,
        "experiment_name": args.experiment_name,
        "iceberg_snapshot_id": report.get("mart_iceberg_snapshot_id"),
        "git_commit_sha": commit_sha,
        "mlflow_s3_prefix": args.mlflow_s3_prefix,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
