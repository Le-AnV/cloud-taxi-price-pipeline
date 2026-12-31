"""Reproducible CLI & AWS Glue 5.0 training/benchmarking entrypoint."""

from __future__ import annotations

import argparse
import gc
import json
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

from taxi_features.schema import (
    ALL_FEATURE_COLUMNS,
    CATEGORICAL_FEATURES,
    FEATURE_CONTRACT_VERSION,
    NUMERIC_FEATURES,
)
from taxi_ml.evaluation import (
    evaluate_distance_sensitivity,
    quantile_metrics,
    regression_metrics,
    segment_evaluation,
)
from taxi_ml.feature_selection import (
    compute_val_permutation_importance,
    run_group_ablation,
    run_year_weight_ablation,
)
from taxi_ml.modeling import (
    FareModelArtifact,
    fit_huber_log1p,
    fit_lgbm_point,
    fit_lgbm_quantiles_cqr,
    fit_xgb_log1p,
    heuristic_tariff,
)
from taxi_ml.preprocessing import assert_no_feature_leakage
from taxi_ml.tracking import log_benchmark_to_mlflow, resolve_git_commit_sha


def _parse_bool(val: str | bool | None) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    return str(val).strip().lower() in ("true", "1", "yes", "y")


def _download_s3_prefix(s3_uri: str, local_dir: Path) -> None:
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


def _upload_dir_to_s3(local_dir: Path, s3_uri: str) -> None:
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


def _resolve_dataset_dir(dataset_dir: str, tmp_ctx: Path | None) -> Path:
    if dataset_dir.startswith("s3://"):
        if tmp_ctx is None:
            raise ValueError("tmp_ctx required for S3 dataset download")
        _download_s3_prefix(dataset_dir, tmp_ctx)
        return tmp_ctx
    return Path(dataset_dir)


def _load_split(local_root: Path, split_name: str) -> pd.DataFrame:
    return pd.read_parquet(local_root / split_name)


def train_baselines(
    dataset_dir: str,
    output_dir: str | Path,
    *,
    random_state: int = 42,
) -> dict[str, Any]:
    """Train reproducible baseline models (retained for fast Task 2 regression)."""
    with tempfile.TemporaryDirectory() as td:
        root = _resolve_dataset_dir(dataset_dir, Path(td))
        train_df = _load_split(root, "train")
        val_df = _load_split(root, "val")
        test_clean_df = _load_split(root, "test_clean")
        test_full_df = _load_split(root, "test_full_valid")

    feature_cols = list(ALL_FEATURE_COLUMNS)
    assert_no_feature_leakage(feature_cols)

    x_train = train_df[feature_cols]
    y_train = train_df["fare_amount"].to_numpy(dtype=np.float64)
    eval_splits = {
        "val": val_df,
        "test_clean": test_clean_df,
        "test_full_valid": test_full_df,
    }

    results: dict[str, Any] = {
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "feature_count": len(feature_cols),
        "rows": {
            "train": len(train_df),
            "val": len(val_df),
            "test_clean": len(test_clean_df),
            "test_full_valid": len(test_full_df),
        },
        "models": {},
    }

    results["models"]["heuristic_tariff"] = {
        split_name: regression_metrics(
            split_df["fare_amount"].to_numpy(dtype=np.float64),
            heuristic_tariff(split_df),
        )
        for split_name, split_df in eval_splits.items()
    }

    ridge_pipe = Pipeline(
        steps=[
            (
                "preprocess",
                ColumnTransformer(
                    transformers=[
                        ("num", StandardScaler(), list(NUMERIC_FEATURES)),
                        (
                            "cat",
                            OneHotEncoder(handle_unknown="ignore"),
                            list(CATEGORICAL_FEATURES),
                        ),
                    ]
                ),
            ),
            ("model", Ridge(alpha=1.0)),
        ]
    )
    ridge_pipe.fit(x_train, np.log1p(y_train))
    results["models"]["ridge_log1p"] = {
        split_name: regression_metrics(
            split_df["fare_amount"].to_numpy(dtype=np.float64),
            np.maximum(0.0, np.expm1(ridge_pipe.predict(split_df[feature_cols]))),
        )
        for split_name, split_df in eval_splits.items()
    }

    hgbr_pipe = Pipeline(
        steps=[
            (
                "preprocess",
                ColumnTransformer(
                    transformers=[
                        ("num", "passthrough", list(NUMERIC_FEATURES)),
                        (
                            "cat",
                            OrdinalEncoder(
                                handle_unknown="use_encoded_value", unknown_value=-1
                            ),
                            list(CATEGORICAL_FEATURES),
                        ),
                    ]
                ),
            ),
            (
                "model",
                HistGradientBoostingRegressor(
                    max_iter=200,
                    learning_rate=0.05,
                    random_state=random_state,
                ),
            ),
        ]
    )
    hgbr_pipe.fit(x_train, y_train)
    results["models"]["hgbr_baseline"] = {
        split_name: regression_metrics(
            split_df["fare_amount"].to_numpy(dtype=np.float64),
            np.maximum(0.0, hgbr_pipe.predict(split_df[feature_cols])),
        )
        for split_name, split_df in eval_splits.items()
    }

    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    (out_path / "metrics.json").write_text(
        json.dumps(results, indent=2, sort_keys=True), encoding="utf-8"
    )
    return results


def run_full_benchmark(
    dataset_dir: str,
    output_dir: str | Path,
    *,
    random_state: int = 42,
    max_train_rows: int | None = None,
    n_estimators: int = 1000,
    ablation_estimators: int = 300,
    ablation_max_rows: int = 500_000,
    enable_mlflow: bool = False,
    mlflow_tracking_uri: str | None = None,
    mlflow_s3_prefix: str | None = None,
    mlflow_experiment: str = "nyc-taxi-fare-prediction",
    git_commit_sha: str | None = None,
) -> dict[str, Any]:
    """Run Task 3 benchmark: ablations, 5 models, CQR quantiles & segments."""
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

    if max_train_rows is not None and len(train_df) > max_train_rows:
        train_df = train_df.sample(
            n=max_train_rows, random_state=random_state
        ).reset_index(drop=True)

    y_val = val_df["fare_amount"].to_numpy(dtype=np.float64)
    y_test_clean = test_clean_df["fare_amount"].to_numpy(dtype=np.float64)
    y_test_full = test_full_df["fare_amount"].to_numpy(dtype=np.float64)

    # 1. Feature group ablation on validation split
    group_ablation = run_group_ablation(
        train_df,
        val_df,
        n_estimators=ablation_estimators,
        max_rows=ablation_max_rows,
        random_state=random_state,
    )

    # 2. 2015-01 weight ablation on validation split
    best_w_2015, year_weight_ablation = run_year_weight_ablation(
        train_df,
        val_df,
        feature_cols,
        n_estimators=ablation_estimators,
        max_rows=ablation_max_rows,
        random_state=random_state,
    )

    is_2015 = (train_df["year_month"].astype(str) == "2015-01").to_numpy()
    if best_w_2015 == 0.0 and np.any(~is_2015):
        fit_df = train_df.loc[~is_2015].reset_index(drop=True)
        fit_weight: np.ndarray | None = None
    else:
        fit_df = train_df
        fit_weight = np.where(is_2015, best_w_2015, 1.0)
    y_fit = fit_df["fare_amount"].to_numpy(dtype=np.float64)

    # 3. Benchmark 5 candidate models strictly selecting champion by val.rmse
    model_results: dict[str, dict[str, dict[str, float]]] = {}
    artifacts: dict[str, FareModelArtifact] = {}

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

    model_results["heuristic_tariff"] = _eval_preds(
        heuristic_tariff(val_df),
        heuristic_tariff(test_clean_df),
        heuristic_tariff(test_full_df),
    )

    huber_art = fit_huber_log1p(
        fit_df, y_fit, feature_cols, sample_weight=fit_weight, random_state=random_state
    )
    artifacts[huber_art.name] = huber_art
    model_results[huber_art.name] = _eval_preds(
        huber_art.predict(val_df),
        huber_art.predict(test_clean_df),
        huber_art.predict(test_full_df),
    )

    lgbm_l2 = fit_lgbm_point(
        fit_df,
        y_fit,
        val_df,
        y_val,
        feature_cols,
        name="lgbm_log1p_l2",
        objective="regression",
        use_log1p=True,
        sample_weight=fit_weight,
        n_estimators=n_estimators,
        random_state=random_state,
    )
    artifacts[lgbm_l2.name] = lgbm_l2
    model_results[lgbm_l2.name] = _eval_preds(
        lgbm_l2.predict(val_df),
        lgbm_l2.predict(test_clean_df),
        lgbm_l2.predict(test_full_df),
    )

    lgbm_huber = fit_lgbm_point(
        fit_df,
        y_fit,
        val_df,
        y_val,
        feature_cols,
        name="lgbm_huber",
        objective="huber",
        use_log1p=False,
        sample_weight=fit_weight,
        n_estimators=n_estimators,
        random_state=random_state,
    )
    artifacts[lgbm_huber.name] = lgbm_huber
    model_results[lgbm_huber.name] = _eval_preds(
        lgbm_huber.predict(val_df),
        lgbm_huber.predict(test_clean_df),
        lgbm_huber.predict(test_full_df),
    )

    xgb_art = fit_xgb_log1p(
        fit_df,
        y_fit,
        val_df,
        y_val,
        feature_cols,
        sample_weight=fit_weight,
        n_estimators=n_estimators,
        random_state=random_state,
    )
    artifacts[xgb_art.name] = xgb_art
    model_results[xgb_art.name] = _eval_preds(
        xgb_art.predict(val_df),
        xgb_art.predict(test_clean_df),
        xgb_art.predict(test_full_df),
    )

    champion_name = min(artifacts.keys(), key=lambda k: model_results[k]["val"]["rmse"])
    champion = artifacts[champion_name]
    gc.collect()

    # 4. Permutation importance on validation split
    perm_importance = compute_val_permutation_importance(
        champion,
        val_df,
        feature_cols,
        sample_rows=min(50_000, len(val_df)),
        n_repeats=3,
        random_state=random_state,
    )

    # 5. Segment evaluation on test_clean & test_full_valid
    champ_tc_pred = champion.predict(test_clean_df)
    champ_tf_pred = champion.predict(test_full_df)
    segments = {
        "champion_test_clean": segment_evaluation(
            test_clean_df, y_test_clean, champ_tc_pred
        ),
        "champion_test_full_valid": segment_evaluation(
            test_full_df, y_test_full, champ_tf_pred
        ),
        "heuristic_test_clean": segment_evaluation(
            test_clean_df, y_test_clean, heuristic_tariff(test_clean_df)
        ),
    }

    # 6. OSRM distance sensitivity on up to 100k test_clean rows
    sens_sample = (
        test_clean_df.sample(n=100_000, random_state=random_state)
        if len(test_clean_df) > 100_000
        else test_clean_df
    )
    distance_sensitivity = evaluate_distance_sensitivity(
        champion.predict,
        sens_sample,
        sens_sample["fare_amount"].to_numpy(dtype=np.float64),
    )

    # 7. LightGBM Quantile (p10/p50/p90) + Conformal Calibration (CQR)
    quantile_bundle = fit_lgbm_quantiles_cqr(
        fit_df,
        y_fit,
        val_df,
        y_val,
        feature_cols,
        sample_weight=fit_weight,
        n_estimators=min(500, n_estimators),
        random_state=random_state,
    )
    raw_tc = quantile_bundle.predict_raw(test_clean_df)
    cal_tc = quantile_bundle.predict_calibrated(test_clean_df)
    raw_tf = quantile_bundle.predict_raw(test_full_df)
    cal_tf = quantile_bundle.predict_calibrated(test_full_df)

    quantile_report = {
        "cqr_q_hat_usd": round(quantile_bundle.q_hat, 6),
        "test_clean_raw": quantile_metrics(y_test_clean, *raw_tc),
        "test_clean_cqr": quantile_metrics(y_test_clean, *cal_tc),
        "test_full_valid_raw": quantile_metrics(y_test_full, *raw_tf),
        "test_full_valid_cqr": quantile_metrics(y_test_full, *cal_tf),
    }

    report: dict[str, Any] = {
        "feature_contract_version": FEATURE_CONTRACT_VERSION,
        "feature_count": len(feature_cols),
        "mart_iceberg_snapshot_id": metadata.get("mart_iceberg_snapshot_id", "unknown"),
        "rows": {
            "train_pool": len(train_df),
            "train_used": len(fit_df),
            "val": len(val_df),
            "test_clean": len(test_clean_df),
            "test_full_valid": len(test_full_df),
        },
        "feature_group_ablation_val": group_ablation,
        "year_2015_weight_ablation_val": year_weight_ablation,
        "selected_2015_weight": best_w_2015,
        "models": model_results,
        "champion_model": champion_name,
        "champion_selection_criterion": "lowest val.rmse (no test peeking)",
        "permutation_importance_val": perm_importance,
        "segment_evaluation": segments,
        "osrm_distance_sensitivity_test_clean": distance_sensitivity,
        "quantile_cqr": quantile_report,
    }

    out_str = str(output_dir)
    if out_str.startswith("s3://"):
        with tempfile.TemporaryDirectory() as out_td:
            local_out = Path(out_td)
            report_path = local_out / "benchmark_report.json"
            champ_path = local_out / "champion_model.joblib"
            quant_path = local_out / "quantile_models.joblib"
            report_path.write_text(
                json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
            )
            joblib.dump(champion, champ_path)
            joblib.dump(quantile_bundle, quant_path)
            if enable_mlflow:
                sha = resolve_git_commit_sha(git_commit_sha)
                run_id = log_benchmark_to_mlflow(
                    report,
                    [report_path, champ_path, quant_path],
                    tracking_uri=mlflow_tracking_uri,
                    mlflow_s3_prefix=mlflow_s3_prefix,
                    experiment_name=mlflow_experiment,
                    git_commit_sha=sha,
                )
                report["mlflow_run_id"] = run_id
                report["git_commit_sha"] = sha
                report_path.write_text(
                    json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
                )
            _upload_dir_to_s3(local_out, out_str)
    else:
        local_out = Path(out_str)
        local_out.mkdir(parents=True, exist_ok=True)
        report_path = local_out / "benchmark_report.json"
        champ_path = local_out / "champion_model.joblib"
        quant_path = local_out / "quantile_models.joblib"
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
        )
        joblib.dump(champion, champ_path)
        joblib.dump(quantile_bundle, quant_path)
        if enable_mlflow:
            sha = resolve_git_commit_sha(git_commit_sha)
            run_id = log_benchmark_to_mlflow(
                report,
                [report_path, champ_path, quant_path],
                tracking_uri=mlflow_tracking_uri,
                mlflow_s3_prefix=mlflow_s3_prefix,
                experiment_name=mlflow_experiment,
                git_commit_sha=sha,
            )
            report["mlflow_run_id"] = run_id
            report["git_commit_sha"] = sha
            report_path.write_text(
                json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
            )

    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Train and benchmark NYC Taxi fare models from prepared splits."
    )
    parser.add_argument(
        "--dataset-dir",
        required=True,
        help="Local directory or S3 prefix containing train/val/test Parquet splits.",
    )
    parser.add_argument(
        "--output-dir",
        default="artifacts/ml_benchmark",
        help="Local directory or S3 prefix for benchmark report and joblib artifacts.",
    )
    parser.add_argument(
        "--mode",
        choices=("benchmark", "baseline", "eta", "demand", "anomaly", "extensions"),
        default="benchmark",
    )
    parser.add_argument("--max-train-rows", type=int, default=None)
    parser.add_argument("--n-estimators", type=int, default=1000)
    parser.add_argument("--ablation-estimators", type=int, default=300)
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--enable-mlflow", nargs="?", const="true", default="false")
    parser.add_argument("--mlflow-tracking-uri", default=None)
    parser.add_argument("--mlflow-s3-prefix", default=None)
    parser.add_argument("--mlflow-experiment", default="nyc-taxi-fare-prediction")
    parser.add_argument("--git-commit-sha", default=None)
    parser.add_argument("--eta-output-dir", default=None)
    parser.add_argument("--demand-output-dir", default=None)
    parser.add_argument("--anomaly-output-dir", default=None)
    parser.add_argument("--hourly-demand-dir", default=None)
    parser.add_argument("--fare-model-uri", default=None)
    parser.add_argument("--eta-registry-uri", default=None)
    parser.add_argument("--anomaly-staging-uri", default=None)
    args, _ = parser.parse_known_args(argv)

    enable_mlflow = _parse_bool(args.enable_mlflow)
    out_base = str(args.output_dir).rstrip("/")

    if args.mode == "baseline":
        summary = train_baselines(
            dataset_dir=args.dataset_dir,
            output_dir=args.output_dir,
            random_state=args.random_state,
        )
    elif args.mode == "benchmark":
        summary = run_full_benchmark(
            dataset_dir=args.dataset_dir,
            output_dir=args.output_dir,
            random_state=args.random_state,
            max_train_rows=args.max_train_rows,
            n_estimators=args.n_estimators,
            ablation_estimators=args.ablation_estimators,
            enable_mlflow=enable_mlflow,
            mlflow_tracking_uri=args.mlflow_tracking_uri,
            mlflow_s3_prefix=args.mlflow_s3_prefix,
            mlflow_experiment=args.mlflow_experiment,
            git_commit_sha=args.git_commit_sha,
        )
    else:
        from taxi_ml.anomaly import run_fare_anomaly_scoring
        from taxi_ml.demand import run_demand_benchmark
        from taxi_ml.eta import run_eta_benchmark

        eta_out = args.eta_output_dir or f"{out_base}/eta"
        demand_out = args.demand_output_dir or f"{out_base}/demand"
        anomaly_out = args.anomaly_output_dir or f"{out_base}/anomaly"
        hd_dir = (
            args.hourly_demand_dir
            or f"{str(args.dataset_dir).rstrip('/')}/hourly_demand"
        )
        anomaly_staging = (
            args.anomaly_staging_uri or f"{anomaly_out.rstrip('/')}/anomalies.parquet"
        )

        ext_summary: dict[str, Any] = {}
        if args.mode in ("eta", "extensions"):
            ext_summary["eta"] = run_eta_benchmark(
                dataset_dir=args.dataset_dir,
                output_dir=eta_out,
                random_state=args.random_state,
                max_train_rows=args.max_train_rows,
                n_estimators=min(args.n_estimators, 800),
                enable_mlflow=enable_mlflow,
                mlflow_tracking_uri=args.mlflow_tracking_uri,
                mlflow_s3_prefix=args.mlflow_s3_prefix,
                git_commit_sha=args.git_commit_sha,
                registry_uri=args.eta_registry_uri,
            )
            gc.collect()

        if args.mode in ("demand", "extensions"):
            ext_summary["demand"] = run_demand_benchmark(
                hourly_demand_dir=hd_dir,
                output_dir=demand_out,
                random_state=args.random_state,
                n_estimators=min(args.n_estimators, 800),
                enable_mlflow=enable_mlflow,
                mlflow_tracking_uri=args.mlflow_tracking_uri,
                mlflow_s3_prefix=args.mlflow_s3_prefix,
                git_commit_sha=args.git_commit_sha,
            )
            gc.collect()

        if args.mode in ("anomaly", "extensions"):
            if not args.fare_model_uri:
                raise ValueError("--fare-model-uri is required for anomaly/extensions")
            ext_summary["anomaly"] = run_fare_anomaly_scoring(
                dataset_dir=args.dataset_dir,
                fare_model_uri=args.fare_model_uri,
                output_dir=anomaly_out,
                staging_parquet_uri=anomaly_staging,
                random_state=args.random_state,
                enable_mlflow=enable_mlflow,
                mlflow_tracking_uri=args.mlflow_tracking_uri,
                mlflow_s3_prefix=args.mlflow_s3_prefix,
                git_commit_sha=args.git_commit_sha,
            )
            gc.collect()

        summary = ext_summary[args.mode] if args.mode != "extensions" else ext_summary
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
