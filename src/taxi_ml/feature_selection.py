"""Feature group ablation, 2015-01 weight ablation & permutation importance."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd

from taxi_features.schema import (
    ALL_FEATURE_COLUMNS,
    CATEGORICAL_FEATURES,
    CORE_NUMERIC_FEATURES,
    TEMPORAL_NUMERIC_FEATURES,
)
from taxi_ml.evaluation import regression_metrics
from taxi_ml.modeling import FareModelArtifact, fit_lgbm_point

FEATURE_SETS: dict[str, list[str]] = {
    "core_10": list(CORE_NUMERIC_FEATURES) + list(CATEGORICAL_FEATURES),
    "core_plus_temporal_16": (
        list(CORE_NUMERIC_FEATURES)
        + list(TEMPORAL_NUMERIC_FEATURES)
        + list(CATEGORICAL_FEATURES)
    ),
    "full_v3_31": list(ALL_FEATURE_COLUMNS),
}


def _subsample_pair(
    df: pd.DataFrame,
    y: np.ndarray,
    max_rows: int,
    random_state: int,
) -> tuple[pd.DataFrame, np.ndarray]:
    if len(df) <= max_rows:
        return df, y
    rng = np.random.default_rng(random_state)
    idx = rng.choice(len(df), size=max_rows, replace=False)
    return df.iloc[idx].reset_index(drop=True), y[idx]


def run_group_ablation(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    *,
    n_estimators: int = 300,
    max_rows: int = 500_000,
    random_state: int = 42,
) -> dict[str, dict[str, float]]:
    """Compare core_10, core_plus_temporal_16, and full_v3_31 on validation split."""
    y_train_all = train_df["fare_amount"].to_numpy(dtype=np.float64)
    y_val = val_df["fare_amount"].to_numpy(dtype=np.float64)
    tr_sub, y_tr_sub = _subsample_pair(train_df, y_train_all, max_rows, random_state)

    results: dict[str, dict[str, float]] = {}
    for set_name, cols in FEATURE_SETS.items():
        art = fit_lgbm_point(
            tr_sub,
            y_tr_sub,
            val_df,
            y_val,
            cols,
            name=f"ablation_{set_name}",
            objective="regression",
            use_log1p=True,
            n_estimators=n_estimators,
            num_leaves=63,
            random_state=random_state,
        )
        preds = art.predict(val_df)
        results[set_name] = {
            "feature_count": float(len(cols)),
            **regression_metrics(y_val, preds),
        }
    return results


def run_year_weight_ablation(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    feature_cols: Sequence[str],
    *,
    weights: Sequence[float] = (1.0, 0.5, 0.0),
    n_estimators: int = 300,
    max_rows: int = 500_000,
    random_state: int = 42,
) -> tuple[float, dict[str, dict[str, float]]]:
    """Evaluate weighting 2015-01 rows across the 11-month gap on validation split."""
    y_train_all = train_df["fare_amount"].to_numpy(dtype=np.float64)
    y_val = val_df["fare_amount"].to_numpy(dtype=np.float64)
    tr_sub, y_tr_sub = _subsample_pair(train_df, y_train_all, max_rows, random_state)
    is_2015 = (tr_sub["year_month"].astype(str) == "2015-01").to_numpy()

    results: dict[str, dict[str, float]] = {}
    best_weight = float(weights[0])
    best_rmse = float("inf")

    for w_2015 in weights:
        if w_2015 == 0.0 and np.any(~is_2015):
            fit_df = tr_sub.loc[~is_2015].reset_index(drop=True)
            fit_y = y_tr_sub[~is_2015]
            sample_weight = None
        else:
            fit_df = tr_sub
            fit_y = y_tr_sub
            sample_weight = np.where(is_2015, float(w_2015), 1.0)

        art = fit_lgbm_point(
            fit_df,
            fit_y,
            val_df,
            y_val,
            feature_cols,
            name=f"year_weight_{w_2015}",
            objective="regression",
            use_log1p=True,
            sample_weight=sample_weight,
            n_estimators=n_estimators,
            num_leaves=63,
            random_state=random_state,
        )
        metrics = regression_metrics(y_val, art.predict(val_df))
        results[f"w_2015_{w_2015}"] = {
            "train_rows": len(fit_df),
            **metrics,
        }
        if metrics["rmse"] < best_rmse:
            best_rmse = metrics["rmse"]
            best_weight = float(w_2015)

    return best_weight, results


def compute_val_permutation_importance(
    artifact: FareModelArtifact,
    val_df: pd.DataFrame,
    feature_cols: Sequence[str],
    *,
    sample_rows: int = 50_000,
    n_repeats: int = 3,
    random_state: int = 42,
) -> list[dict[str, Any]]:
    """Compute RMSE-delta permutation importance on a validation subsample."""
    rng = np.random.default_rng(random_state)
    y_val = val_df["fare_amount"].to_numpy(dtype=np.float64)
    eval_df, eval_y = _subsample_pair(val_df, y_val, sample_rows, random_state)
    base_rmse = regression_metrics(eval_y, artifact.predict(eval_df))["rmse"]

    importances: list[dict[str, Any]] = []
    for col in feature_cols:
        deltas = []
        orig_values = eval_df[col].to_numpy().copy()
        work_df = eval_df.copy()
        for _ in range(n_repeats):
            perm = orig_values[rng.permutation(len(orig_values))]
            work_df[col] = perm
            perm_rmse = regression_metrics(eval_y, artifact.predict(work_df))["rmse"]
            deltas.append(perm_rmse - base_rmse)
        importances.append(
            {
                "feature": col,
                "rmse_delta_mean": round(float(np.mean(deltas)), 6),
                "rmse_delta_std": round(float(np.std(deltas)), 6),
            }
        )
    importances.sort(key=lambda item: item["rmse_delta_mean"], reverse=True)
    return importances
