"""Leakage guards, preprocessing rules, temporal split & PSI drift metrics."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from taxi_features.schema import ALL_FEATURE_COLUMNS

if TYPE_CHECKING:
    import pandas as pd

# Columns strictly forbidden as model inputs (post-trip, identifiers, target, calendar).
PROHIBITED_ML_FEATURES: frozenset[str] = frozenset(
    {
        "dropoff_datetime",
        "duration_minutes",
        "avg_speed_mph",
        "total_amount",
        "tip_amount",
        "extra_amount",
        "mta_tax_amount",
        "tolls_amount",
        "improvement_surcharge",
        "payment_type_key",
        "payment_name",
        "fare_per_mile",
        "tip_percentage",
        "year",
        "month",
        "year_month",
        "trip_id",
        "split",
        "fare_amount",
    }
)

# Payment types excluded in Tier 1 (Unknown=-1, No Charge=3, Dispute=4, Voided=6).
EXCLUDED_PAYMENT_TYPE_KEYS: tuple[int, ...] = (-1, 3, 4, 6)

DISTANCE_BUCKET_LABELS: tuple[str, ...] = ("lt_1mi", "1_3mi", "3_10mi", "gt_10mi")


@dataclass(frozen=True)
class PreprocessingConfig:
    """Declarative Tier 1 (universal) & Tier 2 (physical sanity) filtering rules."""

    # Tier 1: universal validity across train, val, and ALL test splits.
    min_fare_amount: float = 2.50
    min_trip_distance_miles: float = 0.05
    max_trip_distance_miles: float = 60.0
    min_latitude: float = 40.50
    max_latitude: float = 41.00
    min_longitude: float = -74.50
    max_longitude: float = -72.50
    max_haversine_miles: float = 60.0
    excluded_payment_type_keys: tuple[int, ...] = EXCLUDED_PAYMENT_TYPE_KEYS
    excluded_rate_code_keys: tuple[int, ...] = (-1,)

    # Tier 2: physical/meter consistency (train, val, and test_clean only).
    min_distance_to_haversine_ratio: float = 0.85
    min_avg_speed_mph: float = 1.0
    max_avg_speed_mph: float = 75.0
    max_clean_fare_amount: float = 250.0
    std_rate_min_fare_per_mile: float = 1.5
    std_rate_max_fare_per_mile: float = 40.0
    std_rate_min_distance_check: float = 0.5


def assert_no_feature_leakage(
    columns: Sequence[str],
    *,
    allow_subset: bool = False,
) -> None:
    """Raise ValueError if feature columns contain leakage or deviate from contract."""
    col_set = set(columns)
    leaked = sorted(col_set & PROHIBITED_ML_FEATURES)
    if leaked:
        raise ValueError(f"Prohibited leakage columns detected: {leaked}")

    allowed = set(ALL_FEATURE_COLUMNS)
    unknown = sorted(col_set - allowed)
    if unknown:
        raise ValueError(f"Columns not present in fare_features_v3 contract: {unknown}")

    if not allow_subset and list(columns) != list(ALL_FEATURE_COLUMNS):
        raise ValueError(
            "Feature columns do not match exact fare_features_v3 order. "
            f"Expected {len(ALL_FEATURE_COLUMNS)} columns, got {len(columns)}."
        )


def assign_temporal_split(pickup_datetime: datetime) -> str:
    """Assign strict temporal split for a NYC local pickup timestamp.

    - train: 2015-01, 2016-01, and 2016-02-01..2016-02-14
    - val:   2016-02-15..2016-02-29
    - test:  2016-03-01..2016-03-31
    """
    ym = f"{pickup_datetime.year:04d}-{pickup_datetime.month:02d}"
    if ym in ("2015-01", "2016-01") or (ym == "2016-02" and pickup_datetime.day <= 14):
        return "train"
    if ym == "2016-02" and pickup_datetime.day >= 15:
        return "val"
    if ym == "2016-03":
        return "test"
    raise ValueError(f"Timestamp outside expected Phase 6 months: {pickup_datetime!r}")


def assign_distance_bucket(trip_distance_miles: float) -> str:
    """Map trip distance in miles to canonical stratification/evaluation bucket."""
    if trip_distance_miles < 1.0:
        return "lt_1mi"
    if trip_distance_miles < 3.0:
        return "1_3mi"
    if trip_distance_miles < 10.0:
        return "3_10mi"
    return "gt_10mi"


def classify_psi(psi_value: float) -> str:
    """Classify Population Stability Index severity."""
    if psi_value < 0.10:
        return "stable"
    if psi_value < 0.25:
        return "moderate_drift"
    return "significant_drift"


def compute_psi_from_proportions(
    expected_props: Iterable[float],
    actual_props: Iterable[float],
    *,
    epsilon: float = 1e-6,
) -> float:
    """Compute PSI = sum((actual - expected) * ln(actual / expected))."""
    exp_list = list(expected_props)
    act_list = list(actual_props)
    if len(exp_list) != len(act_list) or not exp_list:
        raise ValueError("expected_props and actual_props must be non-empty & same len")

    exp_sum = sum(max(0.0, v) for v in exp_list)
    act_sum = sum(max(0.0, v) for v in act_list)
    if exp_sum <= 0.0 or act_sum <= 0.0:
        raise ValueError("Distribution sums must be positive")

    psi = 0.0
    for e_raw, a_raw in zip(exp_list, act_list, strict=True):
        e = max(e_raw / exp_sum, epsilon)
        a = max(a_raw / act_sum, epsilon)
        psi += (a - e) * math.log(a / e)
    return float(psi)


def compute_categorical_psi(
    expected_counts: Mapping[str, int | float],
    actual_counts: Mapping[str, int | float],
    *,
    epsilon: float = 1e-6,
) -> float:
    """Compute PSI between two categorical frequency mappings."""
    categories = sorted(set(expected_counts.keys()) | set(actual_counts.keys()))
    exp_vals = [float(expected_counts.get(cat, 0.0)) for cat in categories]
    act_vals = [float(actual_counts.get(cat, 0.0)) for cat in categories]
    return compute_psi_from_proportions(exp_vals, act_vals, epsilon=epsilon)


def compute_numeric_psi(
    expected_values: Sequence[float],
    actual_values: Sequence[float],
    *,
    bin_edges: Sequence[float],
    epsilon: float = 1e-6,
) -> float:
    """Compute PSI between numeric sequences using fixed histogram bin edges."""
    if len(bin_edges) < 2:
        raise ValueError(
            "bin_edges must contain at least 2 monotonically increasing edges"
        )

    def _bin_counts(values: Sequence[float]) -> list[float]:
        counts = [0.0] * (len(bin_edges) - 1)
        last_idx = len(counts) - 1
        for val in values:
            if val <= bin_edges[0]:
                counts[0] += 1.0
            elif val >= bin_edges[-1]:
                counts[last_idx] += 1.0
            else:
                for idx in range(len(counts)):
                    if bin_edges[idx] <= val < bin_edges[idx + 1]:
                        counts[idx] += 1.0
                        break
        return counts

    return compute_psi_from_proportions(
        _bin_counts(expected_values),
        _bin_counts(actual_values),
        epsilon=epsilon,
    )


def apply_preprocessing_pandas(
    df: pd.DataFrame,
    config: PreprocessingConfig | None = None,
) -> pd.DataFrame:
    """Apply Tier 1 filtering, Tier 2 eligibility flags, split & bucket in Pandas.

    Mirrors the exact PySpark logic in ``taxi_ml.prepare`` for local unit testing.
    """
    import numpy as np
    import pandas as pd

    from taxi_features.engineering import compute_features_dataframe

    cfg = config or PreprocessingConfig()
    work = df.copy()
    feat_df = compute_features_dataframe(work)
    hav = feat_df["haversine_dist"]

    # Tier 1 universal validity mask (NO target tail cherry-picking).
    tier1_mask = (
        ~work["payment_type_key"].isin(cfg.excluded_payment_type_keys)
        & ~work["rate_code_key"].isin(cfg.excluded_rate_code_keys)
        & (work["fare_amount"] >= cfg.min_fare_amount)
        & (work["trip_distance_miles"] >= cfg.min_trip_distance_miles)
        & (work["trip_distance_miles"] <= cfg.max_trip_distance_miles)
        & (work["pickup_latitude"].between(cfg.min_latitude, cfg.max_latitude))
        & (work["dropoff_latitude"].between(cfg.min_latitude, cfg.max_latitude))
        & (work["pickup_longitude"].between(cfg.min_longitude, cfg.max_longitude))
        & (work["dropoff_longitude"].between(cfg.min_longitude, cfg.max_longitude))
        & (hav <= cfg.max_haversine_miles)
    )

    work = work.loc[tier1_mask].copy()
    feat_df = feat_df.loc[tier1_mask].copy()
    hav = feat_df["haversine_dist"]

    duration_hours = work["duration_minutes"] / 60.0
    avg_speed_mph = np.where(
        duration_hours > 0.0,
        work["trip_distance_miles"]
        / np.where(duration_hours > 0.0, duration_hours, 1.0),
        np.nan,
    )
    fare_per_mile = work["fare_amount"] / work["trip_distance_miles"]

    std_meter_ok = (
        (work["rate_code_key"] != 1)
        | (work["trip_distance_miles"] < cfg.std_rate_min_distance_check)
        | (
            (fare_per_mile >= cfg.std_rate_min_fare_per_mile)
            & (fare_per_mile <= cfg.std_rate_max_fare_per_mile)
        )
    )
    tier2_mask = (
        (work["trip_distance_miles"] >= hav * cfg.min_distance_to_haversine_ratio)
        & (avg_speed_mph >= cfg.min_avg_speed_mph)
        & (avg_speed_mph <= cfg.max_avg_speed_mph)
        & (work["fare_amount"] <= cfg.max_clean_fare_amount)
        & std_meter_ok
    )

    pickup_dt = pd.to_datetime(work["pickup_datetime"])
    year_month = pickup_dt.dt.strftime("%Y-%m")
    split = [assign_temporal_split(ts.to_pydatetime()) for ts in pickup_dt]
    distance_bucket = [
        assign_distance_bucket(float(d)) for d in work["trip_distance_miles"]
    ]
    is_metered_or_flat = (work["rate_code_key"] != 5).astype(np.int64)

    result = pd.DataFrame(
        {
            "trip_id": work["trip_id"].to_numpy(),
            "pickup_datetime": pickup_dt.to_numpy(),
            "year_month": year_month.to_numpy(),
            "split": np.array(split, dtype=object),
            "distance_bucket": np.array(distance_bucket, dtype=object),
            "is_metered_or_flat_rate": is_metered_or_flat.to_numpy(),
            "is_clean_train_eligible": tier2_mask.astype(np.int64).to_numpy(),
            "fare_amount": work["fare_amount"].to_numpy(dtype=np.float64),
            "duration_minutes": work["duration_minutes"].to_numpy(dtype=np.float64),
        },
        index=work.index,
    )
    for col in ALL_FEATURE_COLUMNS:
        result[col] = feat_df[col].to_numpy()

    return result
