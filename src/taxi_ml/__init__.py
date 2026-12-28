"""Reproducible ML preprocessing, training, and evaluation for NYC Taxi fares."""

from taxi_ml.preprocessing import (
    DISTANCE_BUCKET_LABELS,
    PROHIBITED_ML_FEATURES,
    PreprocessingConfig,
    assert_no_feature_leakage,
    assign_distance_bucket,
    assign_temporal_split,
    classify_psi,
    compute_categorical_psi,
    compute_numeric_psi,
)

__version__ = "0.1.0"

__all__ = [
    "DISTANCE_BUCKET_LABELS",
    "PROHIBITED_ML_FEATURES",
    "PreprocessingConfig",
    "__version__",
    "assert_no_feature_leakage",
    "assign_distance_bucket",
    "assign_temporal_split",
    "classify_psi",
    "compute_categorical_psi",
    "compute_numeric_psi",
]
