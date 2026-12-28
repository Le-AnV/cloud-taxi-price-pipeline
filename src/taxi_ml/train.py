"""Reproducible CLI training entrypoint reading prepared Gold ML splits."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

from taxi_features.schema import (
    ALL_FEATURE_COLUMNS,
    CATEGORICAL_FEATURES,
    FEATURE_CONTRACT_VERSION,
    NUMERIC_FEATURES,
)
from taxi_ml.preprocessing import assert_no_feature_leakage


def _heuristic_predict(df: pd.DataFrame) -> np.ndarray:
    """Simple NYC TLC 2015-2016 tariff heuristic baseline."""
    metered = 2.50 + 2.50 * df["trip_distance_miles"].to_numpy(dtype=np.float64)
    return np.where(df["rate_code_name"].to_numpy() == "JFK", 52.0, metered)


def _regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    rmse = float(root_mean_squared_error(y_true, y_pred))
    mae = float(mean_absolute_error(y_true, y_pred))
    r2 = float(r2_score(y_true, y_pred))
    wape = float(np.sum(np.abs(y_true - y_pred)) / max(np.sum(np.abs(y_true)), 1e-9))
    return {
        "rmse": round(rmse, 6),
        "mae": round(mae, 6),
        "r2": round(r2, 6),
        "wape": round(wape, 6),
    }


def _load_split(dataset_dir: str, split_name: str) -> pd.DataFrame:
    path = f"{dataset_dir.rstrip('/')}/{split_name}"
    return pd.read_parquet(path)


def train_baselines(
    dataset_dir: str,
    output_dir: str | Path,
    *,
    random_state: int = 42,
) -> dict[str, Any]:
    """Train reproducible baseline models on prepared temporal Parquet splits."""
    train_df = _load_split(dataset_dir, "train")
    val_df = _load_split(dataset_dir, "val")
    test_clean_df = _load_split(dataset_dir, "test_clean")
    test_full_df = _load_split(dataset_dir, "test_full_valid")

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

    # Baseline 0: Heuristic tariff
    results["models"]["heuristic_tariff"] = {
        split_name: _regression_metrics(
            split_df["fare_amount"].to_numpy(dtype=np.float64),
            _heuristic_predict(split_df),
        )
        for split_name, split_df in eval_splits.items()
    }

    # Baseline 1: Ridge on log1p(fare_amount)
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
        split_name: _regression_metrics(
            split_df["fare_amount"].to_numpy(dtype=np.float64),
            np.maximum(0.0, np.expm1(ridge_pipe.predict(split_df[feature_cols]))),
        )
        for split_name, split_df in eval_splits.items()
    }

    # Baseline 2: HistGradientBoostingRegressor (sklearn reference before LightGBM)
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
        split_name: _regression_metrics(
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


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Train baseline NYC Taxi fare models from prepared splits."
    )
    parser.add_argument(
        "--dataset-dir",
        required=True,
        help="Local directory or S3 prefix containing train/val/test Parquet splits.",
    )
    parser.add_argument(
        "--output-dir",
        default="artifacts/ml_baseline",
        help="Directory to write metrics.json.",
    )
    parser.add_argument("--random-state", type=int, default=42)
    args = parser.parse_args(argv)

    summary = train_baselines(
        dataset_dir=args.dataset_dir,
        output_dir=args.output_dir,
        random_state=args.random_state,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
