"""Causal expanding-window hourly grid demand forecasting on mart_hourly_demand."""

from __future__ import annotations

import calendar
import json
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OrdinalEncoder

from taxi_features.constants import (
    EARTH_RADIUS_MILES,
    MANHATTAN_COS,
    MANHATTAN_SIN,
    NYC_LANDMARKS,
)
from taxi_ml.evaluation import regression_metrics
from taxi_ml.modeling import duan_smearing_factor
from taxi_ml.tracking import log_extension_run_to_mlflow, resolve_git_commit_sha

_FIDI_COORDS: tuple[float, float] = (40.7075, -74.0113)

DEMAND_NUMERIC_FEATURES: tuple[str, ...] = (
    "pickup_grid_lat",
    "pickup_grid_lon",
    "grid_rot_x",
    "grid_rot_y",
    "dist_midtown",
    "dist_jfk",
    "dist_lga",
    "dist_ewr",
    "dist_fidi",
    "pickup_day_of_week",
    "is_weekend",
    "pickup_hour",
    "is_rush_hour",
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "hist_slot_demand",
    "hist_cell_hour_demand",
    "hist_cell_dow_demand",
    "hist_cell_mean_demand",
    "hist_cell_observed",
)
DEMAND_CATEGORICAL_FEATURES: tuple[str, ...] = ("time_of_day_bucket",)
DEMAND_FEATURE_COLUMNS: tuple[str, ...] = (
    *DEMAND_NUMERIC_FEATURES,
    *DEMAND_CATEGORICAL_FEATURES,
)


def weekday_occurrences_in_month(year_month: str, iso_day_of_week: int) -> int:
    """Return exact count (4 or 5) of ISO weekday (1=Mon..7=Sun) in YYYY-MM."""
    year_str, month_str = year_month.split("-")
    year, month = int(year_str), int(month_str)
    if not (1 <= iso_day_of_week <= 7):
        raise ValueError(f"iso_day_of_week must be in 1..7, got {iso_day_of_week}")
    col_idx = iso_day_of_week - 1  # calendar.monthcalendar uses 0=Mon..6=Sun
    return sum(1 for week in calendar.monthcalendar(year, month) if week[col_idx] != 0)


def _haversine_vec(
    lat1: np.ndarray, lon1: np.ndarray, lat2: float, lon2: float
) -> np.ndarray:
    phi1 = np.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = np.radians(lat2 - lat1)
    dlambda = np.radians(lon2 - lon1)
    a = (
        np.sin(dphi / 2.0) ** 2
        + np.cos(phi1) * math.cos(phi2) * np.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def _add_static_features(df: pd.DataFrame) -> pd.DataFrame:
    work = df.loc[
        (df["pickup_location_key"] != -1)
        & df["pickup_grid_lat"].notna()
        & df["pickup_grid_lon"].notna()
    ].copy()
    lat = work["pickup_grid_lat"].to_numpy(dtype=np.float64)
    lon = work["pickup_grid_lon"].to_numpy(dtype=np.float64)
    work["grid_rot_x"] = MANHATTAN_COS * lon + MANHATTAN_SIN * lat
    work["grid_rot_y"] = -MANHATTAN_SIN * lon + MANHATTAN_COS * lat
    work["dist_midtown"] = _haversine_vec(lat, lon, *NYC_LANDMARKS["midtown"])
    work["dist_jfk"] = _haversine_vec(lat, lon, *NYC_LANDMARKS["jfk"])
    work["dist_lga"] = _haversine_vec(lat, lon, *NYC_LANDMARKS["lga"])
    work["dist_ewr"] = _haversine_vec(lat, lon, *NYC_LANDMARKS["ewr"])
    work["dist_fidi"] = _haversine_vec(lat, lon, *_FIDI_COORDS)

    hour = work["pickup_hour"].to_numpy(dtype=np.float64)
    dow = work["pickup_day_of_week"].to_numpy(dtype=np.float64)
    work["hour_sin"] = np.sin(2.0 * math.pi * hour / 24.0)
    work["hour_cos"] = np.cos(2.0 * math.pi * hour / 24.0)
    work["dow_sin"] = np.sin(2.0 * math.pi * (dow - 1.0) / 7.0)
    work["dow_cos"] = np.cos(2.0 * math.pi * (dow - 1.0) / 7.0)
    work["is_weekend"] = work["is_weekend"].astype(int)
    work["is_rush_hour"] = work["is_rush_hour"].astype(int)
    work["time_of_day_bucket"] = (
        work["time_of_day_bucket"].fillna("Unknown").astype(str)
    )

    occ = np.array(
        [
            weekday_occurrences_in_month(str(ym), int(d))
            for ym, d in zip(
                work["year_month"].astype(str),
                work["pickup_day_of_week"].astype(int),
                strict=True,
            )
        ],
        dtype=np.float64,
    )
    work["weekday_occurrences"] = occ
    work["avg_hourly_trips"] = work["trip_count"].to_numpy(dtype=np.float64) / occ
    return work


def _attach_causal_lags(
    target_df: pd.DataFrame, history_df: pd.DataFrame
) -> pd.DataFrame:
    """Attach strictly causal historical demand means from prior months only."""
    out = target_df.copy()
    global_mean = float(history_df["avg_hourly_trips"].mean())

    slot = (
        history_df.groupby(
            ["pickup_location_key", "pickup_day_of_week", "pickup_hour"],
            as_index=False,
        )["avg_hourly_trips"]
        .mean()
        .rename(columns={"avg_hourly_trips": "_slot_mean"})
    )
    cell_hour = (
        history_df.groupby(["pickup_location_key", "pickup_hour"], as_index=False)[
            "avg_hourly_trips"
        ]
        .mean()
        .rename(columns={"avg_hourly_trips": "_cell_hour_mean"})
    )
    cell_dow = (
        history_df.groupby(
            ["pickup_location_key", "pickup_day_of_week"], as_index=False
        )["avg_hourly_trips"]
        .mean()
        .rename(columns={"avg_hourly_trips": "_cell_dow_mean"})
    )
    cell_mean = (
        history_df.groupby(["pickup_location_key"], as_index=False)["avg_hourly_trips"]
        .mean()
        .rename(columns={"avg_hourly_trips": "_cell_mean"})
    )

    out = out.merge(
        slot,
        on=["pickup_location_key", "pickup_day_of_week", "pickup_hour"],
        how="left",
    )
    out = out.merge(cell_hour, on=["pickup_location_key", "pickup_hour"], how="left")
    out = out.merge(
        cell_dow, on=["pickup_location_key", "pickup_day_of_week"], how="left"
    )
    out = out.merge(cell_mean, on=["pickup_location_key"], how="left")

    out["hist_cell_observed"] = out["_cell_mean"].notna().astype(np.float32)
    cell_filled = out["_cell_mean"].fillna(global_mean)
    ch_filled = out["_cell_hour_mean"].fillna(cell_filled)
    cd_filled = out["_cell_dow_mean"].fillna(cell_filled)
    slot_filled = out["_slot_mean"].fillna(ch_filled)

    out["hist_slot_demand"] = slot_filled.astype(np.float64)
    out["hist_cell_hour_demand"] = ch_filled.astype(np.float64)
    out["hist_cell_dow_demand"] = cd_filled.astype(np.float64)
    out["hist_cell_mean_demand"] = cell_filled.astype(np.float64)

    return out.drop(
        columns=["_slot_mean", "_cell_hour_mean", "_cell_dow_mean", "_cell_mean"]
    )


def build_demand_feature_splits(
    raw_df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Build strictly causal expanding-window train/val/test demand splits.

    - train (2016-01): lag profiles from 2015-01 only
    - val   (2016-02): lag profiles from 2015-01 + 2016-01
    - test  (2016-03): lag profiles from 2015-01 + 2016-01 + 2016-02
    """
    enriched = _add_static_features(raw_df)
    m_2015_01 = enriched.loc[enriched["year_month"] == "2015-01"]
    m_2016_01 = enriched.loc[enriched["year_month"] == "2016-01"]
    m_2016_02 = enriched.loc[enriched["year_month"] == "2016-02"]
    m_2016_03 = enriched.loc[enriched["year_month"] == "2016-03"]

    if any(len(part) == 0 for part in (m_2015_01, m_2016_01, m_2016_02, m_2016_03)):
        raise ValueError(
            "mart_hourly_demand must contain rows for all 4 months: "
            "2015-01, 2016-01, 2016-02, 2016-03"
        )

    train_df = _attach_causal_lags(m_2016_01, m_2015_01)
    val_df = _attach_causal_lags(
        m_2016_02, pd.concat([m_2015_01, m_2016_01], ignore_index=True)
    )
    test_df = _attach_causal_lags(
        m_2016_03, pd.concat([m_2015_01, m_2016_01, m_2016_02], ignore_index=True)
    )
    return (
        train_df.reset_index(drop=True),
        val_df.reset_index(drop=True),
        test_df.reset_index(drop=True),
    )


def _build_demand_preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            ("num", "passthrough", list(DEMAND_NUMERIC_FEATURES)),
            (
                "cat",
                OrdinalEncoder(
                    handle_unknown="use_encoded_value",
                    unknown_value=-1,
                    dtype=np.float32,
                ),
                list(DEMAND_CATEGORICAL_FEATURES),
            ),
        ],
        remainder="drop",
    )


@dataclass
class DemandModelArtifact:
    name: str
    feature_columns: list[str]
    preprocessor: Any
    model: Any
    use_log1p: bool = False
    smearing_factor: float = 1.0

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        x_mat = np.asarray(
            self.preprocessor.transform(df[self.feature_columns]), dtype=np.float32
        )
        preds = np.asarray(self.model.predict(x_mat), dtype=np.float64)
        if self.use_log1p:
            preds = self.smearing_factor * np.exp(np.clip(preds, -5.0, 12.0)) - 1.0
        return np.maximum(0.0, preds)


def _demand_segments(
    df: pd.DataFrame, y_true: np.ndarray, y_pred: np.ndarray
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "by_demand_tier": {},
        "by_time_regime": {},
    }
    tiers = {
        "low_lt_5": y_true < 5.0,
        "mid_5_50": (y_true >= 5.0) & (y_true < 50.0),
        "high_ge_50": y_true >= 50.0,
    }
    for label, mask in tiers.items():
        if np.any(mask):
            out["by_demand_tier"][label] = {
                "n_rows": int(np.sum(mask)),
                **regression_metrics(y_true[mask], y_pred[mask]),
            }

    rush = df["is_rush_hour"].to_numpy() == 1
    night = (~rush) & (df["time_of_day_bucket"].astype(str) == "Night")
    off_peak = (~rush) & (~night)
    for label, mask in (
        ("rush_hour", rush),
        ("night", night),
        ("off_peak", off_peak),
    ):
        if np.any(mask):
            out["by_time_regime"][label] = {
                "n_rows": int(np.sum(mask)),
                **regression_metrics(y_true[mask], y_pred[mask]),
            }
    return out


def run_demand_benchmark(
    hourly_demand_dir: str,
    output_dir: str | Path,
    *,
    random_state: int = 42,
    n_estimators: int = 800,
    enable_mlflow: bool = False,
    mlflow_tracking_uri: str | None = None,
    mlflow_s3_prefix: str | None = None,
    mlflow_experiment: str = "nyc-taxi-hourly-demand",
    git_commit_sha: str | None = None,
) -> dict[str, Any]:
    """Train and benchmark hourly grid demand models (causal expanding window)."""
    import lightgbm as lgb
    import xgboost as xgb

    from taxi_ml.train import _resolve_dataset_dir, _upload_dir_to_s3

    with tempfile.TemporaryDirectory() as td:
        root = _resolve_dataset_dir(hourly_demand_dir, Path(td))
        raw_df = pd.read_parquet(root)

    train_df, val_df, test_df = build_demand_feature_splits(raw_df)
    cols = list(DEMAND_FEATURE_COLUMNS)
    y_tr = train_df["avg_hourly_trips"].to_numpy(dtype=np.float64)
    y_va = val_df["avg_hourly_trips"].to_numpy(dtype=np.float64)
    y_te = test_df["avg_hourly_trips"].to_numpy(dtype=np.float64)

    pre = _build_demand_preprocessor()
    x_tr = np.asarray(pre.fit_transform(train_df[cols]), dtype=np.float32)
    x_va = np.asarray(pre.transform(val_df[cols]), dtype=np.float32)

    results: dict[str, dict[str, dict[str, float]]] = {}
    artifacts: dict[str, DemandModelArtifact] = {}

    results["seasonal_persistence_baseline"] = {
        "val": regression_metrics(
            y_va, val_df["hist_slot_demand"].to_numpy(dtype=np.float64)
        ),
        "test": regression_metrics(
            y_te, test_df["hist_slot_demand"].to_numpy(dtype=np.float64)
        ),
    }

    # 1. LightGBM Poisson
    lgb_pois = lgb.LGBMRegressor(
        objective="poisson",
        n_estimators=n_estimators,
        learning_rate=0.05,
        num_leaves=63,
        min_child_samples=50,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        random_state=random_state,
        n_jobs=-1,
        verbose=-1,
    )
    lgb_pois.fit(
        x_tr,
        y_tr,
        eval_set=[(x_va, y_va)],
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)],
    )
    art_pois = DemandModelArtifact(
        name="lgbm_demand_poisson",
        feature_columns=cols,
        preprocessor=pre,
        model=lgb_pois,
        use_log1p=False,
    )
    artifacts[art_pois.name] = art_pois
    results[art_pois.name] = {
        "val": regression_metrics(y_va, art_pois.predict(val_df)),
        "test": regression_metrics(y_te, art_pois.predict(test_df)),
    }

    # 2. LightGBM log1p L2 + Duan smearing
    y_tr_log = np.log1p(y_tr)
    y_va_log = np.log1p(y_va)
    lgb_log = lgb.LGBMRegressor(
        objective="regression",
        n_estimators=n_estimators,
        learning_rate=0.05,
        num_leaves=63,
        min_child_samples=50,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        random_state=random_state,
        n_jobs=-1,
        verbose=-1,
    )
    lgb_log.fit(
        x_tr,
        y_tr_log,
        eval_set=[(x_va, y_va_log)],
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)],
    )
    smear = duan_smearing_factor(y_va_log, lgb_log.predict(x_va))
    art_log = DemandModelArtifact(
        name="lgbm_demand_log1p_l2",
        feature_columns=cols,
        preprocessor=pre,
        model=lgb_log,
        use_log1p=True,
        smearing_factor=smear,
    )
    artifacts[art_log.name] = art_log
    results[art_log.name] = {
        "val": regression_metrics(y_va, art_log.predict(val_df)),
        "test": regression_metrics(y_te, art_log.predict(test_df)),
    }

    # 3. XGBoost Poisson
    xgb_pois = xgb.XGBRegressor(
        tree_method="hist",
        objective="count:poisson",
        n_estimators=n_estimators,
        max_depth=8,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        early_stopping_rounds=50,
        random_state=random_state,
        n_jobs=-1,
        verbosity=0,
    )
    xgb_pois.fit(x_tr, y_tr, eval_set=[(x_va, y_va)], verbose=False)
    art_xgb = DemandModelArtifact(
        name="xgb_demand_poisson",
        feature_columns=cols,
        preprocessor=pre,
        model=xgb_pois,
        use_log1p=False,
    )
    artifacts[art_xgb.name] = art_xgb
    results[art_xgb.name] = {
        "val": regression_metrics(y_va, art_xgb.predict(val_df)),
        "test": regression_metrics(y_te, art_xgb.predict(test_df)),
    }

    champion_name = min(artifacts.keys(), key=lambda k: results[k]["val"]["rmse"])
    champion = artifacts[champion_name]
    test_preds = champion.predict(test_df)

    report: dict[str, Any] = {
        "target_name": "avg_hourly_trips",
        "target_unit": "trips_per_weekday_hour_per_500m_cell",
        "split_scheme": (
            "expanding causal window: train=2016-01(hist 2015-01), "
            "val=2016-02(hist 2015-01+2016-01), test=2016-03(hist prior 3m)"
        ),
        "feature_count": len(cols),
        "rows": {
            "raw": len(raw_df),
            "train": len(train_df),
            "val": len(val_df),
            "test": len(test_df),
        },
        "models": results,
        "champion_model": champion_name,
        "champion_selection_criterion": "lowest val.rmse (no test peeking)",
        "segment_evaluation_test": _demand_segments(test_df, y_te, test_preds),
    }

    def _persist(local_out: Path) -> None:
        report_path = local_out / "demand_report.json"
        champ_path = local_out / "demand_champion_model.joblib"
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
        )
        joblib.dump(champion, champ_path)
        if enable_mlflow:
            sha = resolve_git_commit_sha(git_commit_sha)
            flat_metrics: dict[str, float] = {}
            for m_name, split_map in results.items():
                flat_metrics[f"{m_name}_val_rmse"] = float(split_map["val"]["rmse"])
                flat_metrics[f"{m_name}_test_rmse"] = float(split_map["test"]["rmse"])
                flat_metrics[f"{m_name}_test_mae"] = float(split_map["test"]["mae"])
                flat_metrics[f"{m_name}_test_r2"] = float(split_map["test"]["r2"])
            run_id = log_extension_run_to_mlflow(
                metrics=flat_metrics,
                params={
                    "target": "avg_hourly_trips",
                    "feature_count": len(cols),
                    "train_rows": len(train_df),
                    "val_rows": len(val_df),
                    "test_rows": len(test_df),
                    "n_estimators": n_estimators,
                },
                tags={
                    "champion_model": champion_name,
                    "phase": "7-task-1",
                },
                artifact_paths=[report_path, champ_path],
                tracking_uri=mlflow_tracking_uri,
                mlflow_s3_prefix=mlflow_s3_prefix,
                experiment_name=mlflow_experiment,
                git_commit_sha=sha,
                run_name=f"demand-{champion_name}",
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
