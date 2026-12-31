"""Model wrappers, preprocessors, LightGBM/XGBoost trainers & CQR quantile bundle."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import HuberRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

from taxi_features.schema import CATEGORICAL_FEATURES
from taxi_ml.evaluation import apply_cqr, calibrate_cqr
from taxi_ml.preprocessing import assert_no_feature_leakage


def _split_num_cat(feature_cols: Sequence[str]) -> tuple[list[str], list[str]]:
    cat_set = set(CATEGORICAL_FEATURES)
    num_cols = [c for c in feature_cols if c not in cat_set]
    cat_cols = [c for c in feature_cols if c in cat_set]
    return num_cols, cat_cols


def build_tree_preprocessor(feature_cols: Sequence[str]) -> ColumnTransformer:
    """Build ordinal + passthrough ColumnTransformer compatible with raw DataFrames."""
    num_cols, cat_cols = _split_num_cat(feature_cols)
    transformers: list[tuple[str, Any, list[str]]] = [
        ("num", "passthrough", num_cols),
    ]
    if cat_cols:
        transformers.append(
            (
                "cat",
                OrdinalEncoder(
                    handle_unknown="use_encoded_value",
                    unknown_value=-1,
                    dtype=np.float32,
                ),
                cat_cols,
            )
        )
    return ColumnTransformer(transformers=transformers, remainder="drop")


def _to_float32(matrix: Any) -> np.ndarray:
    return np.asarray(matrix, dtype=np.float32)


def duan_smearing_factor(y_log_true: np.ndarray, y_log_pred: np.ndarray) -> float:
    """Compute clipped Duan smearing factor for unbiased log1p back-transformation."""
    residuals = np.clip(y_log_true - y_log_pred, -5.0, 5.0)
    return float(np.mean(np.exp(residuals)))


@dataclass
class FareModelArtifact:
    """Picklable inference artifact wrapping preprocessor, model & target transform."""

    name: str
    feature_columns: list[str]
    preprocessor: Any
    model: Any
    use_log1p: bool = False
    smearing_factor: float = 1.0
    min_fare: float = 2.50

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        """Generate fare_amount (USD) predictions from a DataFrame."""
        x_mat = self.preprocessor.transform(df[self.feature_columns])
        if hasattr(self.model, "predict"):
            raw = self.model.predict(_to_float32(x_mat))
        else:
            raise TypeError(f"Unsupported model type: {type(self.model)!r}")
        preds = np.asarray(raw, dtype=np.float64)
        if self.use_log1p:
            preds = self.smearing_factor * np.exp(np.clip(preds, -5.0, 8.0)) - 1.0
        return np.maximum(self.min_fare, preds)


@dataclass
class QuantileModelBundle:
    """Picklable bundle of LightGBM p10/p50/p90 models plus CQR calibration margin."""

    feature_columns: list[str]
    preprocessor: Any
    model_p10: Any
    model_p50: Any
    model_p90: Any
    q_hat: float
    min_fare: float = 2.50

    def predict_raw(
        self, df: pd.DataFrame
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        x_mat = _to_float32(self.preprocessor.transform(df[self.feature_columns]))
        return (
            np.asarray(self.model_p10.predict(x_mat), dtype=np.float64),
            np.asarray(self.model_p50.predict(x_mat), dtype=np.float64),
            np.asarray(self.model_p90.predict(x_mat), dtype=np.float64),
        )

    def predict_calibrated(
        self, df: pd.DataFrame
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        q10, q50, q90 = self.predict_raw(df)
        return apply_cqr(q10, q50, q90, self.q_hat, min_fare=self.min_fare)


def heuristic_tariff(df: pd.DataFrame) -> np.ndarray:
    """Simple NYC TLC 2015-2016 tariff heuristic baseline."""
    metered = 2.50 + 2.50 * df["trip_distance_miles"].to_numpy(dtype=np.float64)
    return np.where(df["rate_code_name"].to_numpy() == "JFK", 52.0, metered)


def fit_huber_log1p(
    train_df: pd.DataFrame,
    y_train: np.ndarray,
    feature_cols: Sequence[str],
    *,
    sample_weight: np.ndarray | None = None,
    max_rows: int = 300_000,
    random_state: int = 42,
) -> FareModelArtifact:
    """Fit a robust linear HuberRegressor baseline on log1p(fare_amount)."""
    cols = list(feature_cols)
    assert_no_feature_leakage(cols, allow_subset=True)
    num_cols, cat_cols = _split_num_cat(cols)

    if len(train_df) > max_rows:
        rng = np.random.default_rng(random_state)
        idx = rng.choice(len(train_df), size=max_rows, replace=False)
        fit_df = train_df.iloc[idx]
        fit_y = y_train[idx]
        fit_w = sample_weight[idx] if sample_weight is not None else None
    else:
        fit_df = train_df
        fit_y = y_train
        fit_w = sample_weight

    transformers: list[tuple[str, Any, list[str]]] = [
        ("num", StandardScaler(), num_cols),
    ]
    if cat_cols:
        transformers.append(("cat", OneHotEncoder(handle_unknown="ignore"), cat_cols))

    pre = ColumnTransformer(transformers=transformers, remainder="drop")
    x_mat = pre.fit_transform(fit_df[cols])
    y_log = np.log1p(fit_y)
    model = HuberRegressor(max_iter=200, alpha=0.001)
    model.fit(x_mat, y_log, sample_weight=fit_w)
    smearing = duan_smearing_factor(y_log, model.predict(x_mat))

    # Wrap linear pipeline so FareModelArtifact.predict works uniformly.
    return FareModelArtifact(
        name="huber_log1p",
        feature_columns=cols,
        preprocessor=Pipeline(steps=[("ct", pre)]),
        model=model,
        use_log1p=True,
        smearing_factor=smearing,
    )


def fit_lgbm_point(
    train_df: pd.DataFrame,
    y_train: np.ndarray,
    val_df: pd.DataFrame,
    y_val: np.ndarray,
    feature_cols: Sequence[str],
    *,
    name: str,
    objective: str = "regression",
    use_log1p: bool = True,
    alpha: float = 2.0,
    sample_weight: np.ndarray | None = None,
    n_estimators: int = 1000,
    num_leaves: int = 127,
    learning_rate: float = 0.05,
    min_child_samples: int = 100,
    min_fare: float = 2.50,
    random_state: int = 42,
) -> FareModelArtifact:
    """Fit a LightGBM regressor with early stopping on validation split."""
    import lightgbm as lgb

    cols = list(feature_cols)
    assert_no_feature_leakage(cols, allow_subset=True)

    pre = build_tree_preprocessor(cols)
    x_tr = _to_float32(pre.fit_transform(train_df[cols]))
    x_va = _to_float32(pre.transform(val_df[cols]))
    y_tr_fit = np.log1p(y_train) if use_log1p else y_train
    y_va_fit = np.log1p(y_val) if use_log1p else y_val

    params: dict[str, Any] = {
        "objective": objective,
        "n_estimators": n_estimators,
        "learning_rate": learning_rate,
        "num_leaves": num_leaves,
        "min_child_samples": min_child_samples,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.8,
        "random_state": random_state,
        "n_jobs": -1,
        "verbose": -1,
    }
    if objective == "huber":
        params["alpha"] = alpha

    model = lgb.LGBMRegressor(**params)
    model.fit(
        x_tr,
        y_tr_fit,
        sample_weight=sample_weight,
        eval_set=[(x_va, y_va_fit)],
        callbacks=[lgb.early_stopping(stopping_rounds=50, verbose=False)],
    )
    smearing = 1.0
    if use_log1p:
        smearing = duan_smearing_factor(y_va_fit, model.predict(x_va))

    return FareModelArtifact(
        name=name,
        feature_columns=cols,
        preprocessor=pre,
        model=model,
        use_log1p=use_log1p,
        smearing_factor=smearing,
        min_fare=min_fare,
    )


def fit_xgb_log1p(
    train_df: pd.DataFrame,
    y_train: np.ndarray,
    val_df: pd.DataFrame,
    y_val: np.ndarray,
    feature_cols: Sequence[str],
    *,
    sample_weight: np.ndarray | None = None,
    n_estimators: int = 1000,
    max_depth: int = 8,
    learning_rate: float = 0.05,
    min_fare: float = 2.50,
    random_state: int = 42,
) -> FareModelArtifact:
    """Fit an XGBoost hist regressor on log1p(fare_amount) with early stopping."""
    import xgboost as xgb

    cols = list(feature_cols)
    assert_no_feature_leakage(cols, allow_subset=True)

    pre = build_tree_preprocessor(cols)
    x_tr = _to_float32(pre.fit_transform(train_df[cols]))
    x_va = _to_float32(pre.transform(val_df[cols]))
    y_tr_log = np.log1p(y_train)
    y_va_log = np.log1p(y_val)

    model = xgb.XGBRegressor(
        tree_method="hist",
        n_estimators=n_estimators,
        max_depth=max_depth,
        learning_rate=learning_rate,
        subsample=0.8,
        colsample_bytree=0.8,
        early_stopping_rounds=50,
        random_state=random_state,
        n_jobs=-1,
        verbosity=0,
    )
    model.fit(
        x_tr,
        y_tr_log,
        sample_weight=sample_weight,
        eval_set=[(x_va, y_va_log)],
        verbose=False,
    )
    smearing = duan_smearing_factor(y_va_log, model.predict(x_va))
    return FareModelArtifact(
        name="xgb_hist_log1p",
        feature_columns=cols,
        preprocessor=pre,
        model=model,
        use_log1p=True,
        smearing_factor=smearing,
        min_fare=min_fare,
    )


def fit_lgbm_quantiles_cqr(
    train_df: pd.DataFrame,
    y_train: np.ndarray,
    val_df: pd.DataFrame,
    y_val: np.ndarray,
    feature_cols: Sequence[str],
    *,
    sample_weight: np.ndarray | None = None,
    n_estimators: int = 500,
    num_leaves: int = 63,
    learning_rate: float = 0.05,
    min_child_samples: int = 150,
    min_fare: float = 2.50,
    random_state: int = 42,
) -> QuantileModelBundle:
    """Fit LightGBM p10/p50/p90 quantile models and calibrate CQR margin on val."""
    import lightgbm as lgb

    cols = list(feature_cols)
    assert_no_feature_leakage(cols, allow_subset=True)

    pre = build_tree_preprocessor(cols)
    x_tr = _to_float32(pre.fit_transform(train_df[cols]))
    x_va = _to_float32(pre.transform(val_df[cols]))

    models: dict[float, Any] = {}
    for q_alpha in (0.10, 0.50, 0.90):
        reg = lgb.LGBMRegressor(
            objective="quantile",
            alpha=q_alpha,
            n_estimators=n_estimators,
            learning_rate=learning_rate,
            num_leaves=num_leaves,
            min_child_samples=min_child_samples,
            subsample=0.8,
            subsample_freq=1,
            colsample_bytree=0.8,
            random_state=random_state,
            n_jobs=-1,
            verbose=-1,
        )
        reg.fit(
            x_tr,
            y_train,
            sample_weight=sample_weight,
            eval_set=[(x_va, y_val)],
            callbacks=[lgb.early_stopping(stopping_rounds=40, verbose=False)],
        )
        models[q_alpha] = reg

    q10_val = np.asarray(models[0.10].predict(x_va), dtype=np.float64)
    q90_val = np.asarray(models[0.90].predict(x_va), dtype=np.float64)
    q_hat = calibrate_cqr(y_val, q10_val, q90_val, alpha=0.20)

    return QuantileModelBundle(
        feature_columns=cols,
        preprocessor=pre,
        model_p10=models[0.10],
        model_p50=models[0.50],
        model_p90=models[0.90],
        q_hat=q_hat,
        min_fare=min_fare,
    )
