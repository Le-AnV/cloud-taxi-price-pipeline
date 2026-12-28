"""Regression metrics, segment breakdowns, CQR quantiles & OSRM sensitivity."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error

from taxi_features.constants import (
    DETOUR_MIN_HAVERSINE_MILES,
    DETOUR_RATIO_MAX,
    DETOUR_RATIO_MIN,
)


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    """Compute core regression error metrics rounded for JSON reporting."""
    yt = np.asarray(y_true, dtype=np.float64)
    yp = np.asarray(y_pred, dtype=np.float64)
    abs_err = np.abs(yt - yp)
    rmse = float(root_mean_squared_error(yt, yp))
    mae = float(mean_absolute_error(yt, yp))
    r2 = float(r2_score(yt, yp)) if len(yt) >= 2 and np.std(yt) > 0 else 0.0
    wape = float(np.sum(abs_err) / max(float(np.sum(np.abs(yt))), 1e-9))
    return {
        "rmse": round(rmse, 6),
        "mae": round(mae, 6),
        "r2": round(r2, 6),
        "wape": round(wape, 6),
        "median_ae": round(float(np.median(abs_err)), 6),
        "p95_ae": round(float(np.quantile(abs_err, 0.95)), 6),
    }


def _group_metrics(
    mask: np.ndarray,
    y_true: np.ndarray,
    y_pred: np.ndarray,
) -> dict[str, Any]:
    count = int(np.sum(mask))
    if count == 0:
        return {"n_rows": 0}
    return {"n_rows": count, **regression_metrics(y_true[mask], y_pred[mask])}


def segment_evaluation(
    df: pd.DataFrame,
    y_true: np.ndarray,
    y_pred: np.ndarray,
) -> dict[str, Any]:
    """Break down errors by metered/negotiated, rate code, distance & time regime."""
    yt = np.asarray(y_true, dtype=np.float64)
    yp = np.asarray(y_pred, dtype=np.float64)

    metered_mask = df["is_metered_or_flat_rate"].to_numpy() == 1
    by_rate_code = {}
    for code in sorted(df["rate_code_name"].astype(str).unique()):
        by_rate_code[code] = _group_metrics(
            (df["rate_code_name"].astype(str) == code).to_numpy(), yt, yp
        )

    by_distance = {}
    for bucket in ("lt_1mi", "1_3mi", "3_10mi", "gt_10mi"):
        mask = (df["distance_bucket"].astype(str) == bucket).to_numpy()
        if np.any(mask):
            by_distance[bucket] = _group_metrics(mask, yt, yp)

    rush_mask = df["is_rush_hour_window"].to_numpy() == 1
    night_mask = (~rush_mask) & (df["is_night_hours"].to_numpy() == 1)
    off_peak_mask = (~rush_mask) & (~night_mask)

    return {
        "overall": {"n_rows": len(yt), **regression_metrics(yt, yp)},
        "metered_vs_negotiated": {
            "metered_or_flat_rate": _group_metrics(metered_mask, yt, yp),
            "negotiated_fare": _group_metrics(~metered_mask, yt, yp),
        },
        "by_rate_code": by_rate_code,
        "by_distance_bucket": by_distance,
        "by_time_regime": {
            "rush_hour": _group_metrics(rush_mask, yt, yp),
            "night": _group_metrics(night_mask, yt, yp),
            "off_peak_day": _group_metrics(off_peak_mask, yt, yp),
        },
    }


def _pinball_loss(y_true: np.ndarray, y_pred: np.ndarray, alpha: float) -> float:
    diff = y_true - y_pred
    return float(np.mean(np.maximum(alpha * diff, (alpha - 1.0) * diff)))


def calibrate_cqr(
    y_val: np.ndarray,
    q10_val: np.ndarray,
    q90_val: np.ndarray,
    *,
    alpha: float = 0.20,
) -> float:
    """Compute finite-sample conformalized quantile regression margin q_hat."""
    yv = np.asarray(y_val, dtype=np.float64)
    lo = np.asarray(q10_val, dtype=np.float64)
    hi = np.asarray(q90_val, dtype=np.float64)
    scores = np.maximum(lo - yv, yv - hi)
    n = len(yv)
    q_level = min(1.0, (1.0 - alpha) * (1.0 + 1.0 / max(n, 1)))
    return float(np.quantile(scores, q_level))


def apply_cqr(
    q10: np.ndarray,
    q50: np.ndarray,
    q90: np.ndarray,
    q_hat: float,
    *,
    min_fare: float = 2.50,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Apply conformal margin q_hat and enforce min_fare <= lo <= mid <= hi."""
    lo = np.maximum(min_fare, np.asarray(q10, dtype=np.float64) - q_hat)
    hi = np.maximum(lo, np.asarray(q90, dtype=np.float64) + q_hat)
    mid = np.clip(np.asarray(q50, dtype=np.float64), lo, hi)
    return lo, mid, hi


def quantile_metrics(
    y_true: np.ndarray,
    q10: np.ndarray,
    q50: np.ndarray,
    q90: np.ndarray,
) -> dict[str, float]:
    """Compute pinball losses, empirical 80% coverage, width & crossing rate."""
    yt = np.asarray(y_true, dtype=np.float64)
    lo = np.asarray(q10, dtype=np.float64)
    mid = np.asarray(q50, dtype=np.float64)
    hi = np.asarray(q90, dtype=np.float64)
    widths = hi - lo
    covered = (yt >= lo) & (yt <= hi)
    crossed = (lo > mid) | (mid > hi)
    return {
        "pinball_p10": round(_pinball_loss(yt, lo, 0.10), 6),
        "pinball_p50": round(_pinball_loss(yt, mid, 0.50), 6),
        "pinball_p90": round(_pinball_loss(yt, hi, 0.90), 6),
        "coverage_80": round(float(np.mean(covered)), 6),
        "avg_interval_width": round(float(np.mean(widths)), 6),
        "median_interval_width": round(float(np.median(widths)), 6),
        "crossing_rate": round(float(np.mean(crossed)), 6),
    }


def evaluate_distance_sensitivity(
    predict_fn: Callable[[pd.DataFrame], np.ndarray],
    df: pd.DataFrame,
    y_true: np.ndarray,
    *,
    deltas: Sequence[float] = (-0.10, -0.05, 0.0, 0.05, 0.10),
) -> dict[str, dict[str, float]]:
    """Measure robustness when trip_distance_miles shifts (OSRM vs taxi meter)."""
    results: dict[str, dict[str, float]] = {}
    base_dist = df["trip_distance_miles"].to_numpy(dtype=np.float64)
    hav = df["haversine_dist"].to_numpy(dtype=np.float64)
    denom = np.maximum(hav, DETOUR_MIN_HAVERSINE_MILES)

    for delta in deltas:
        perturbed = df.copy()
        new_dist = np.maximum(0.01, base_dist * (1.0 + delta))
        perturbed["trip_distance_miles"] = new_dist
        if "detour_ratio" in perturbed.columns:
            perturbed["detour_ratio"] = np.clip(
                new_dist / denom, DETOUR_RATIO_MIN, DETOUR_RATIO_MAX
            )
        preds = predict_fn(perturbed)
        label = f"{round(delta * 100):+d}%"
        results[label] = regression_metrics(y_true, preds)
    return results
