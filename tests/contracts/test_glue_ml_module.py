"""Contract tests for IAM models/* prefix and Glue 5.0 ML prepare module."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
IAM_GLUE_TF = REPO_ROOT / "infra" / "modules" / "iam_glue" / "main.tf"
GLUE_ML_MAIN_TF = REPO_ROOT / "infra" / "modules" / "glue_ml_job" / "main.tf"
GLUE_ML_VARS_TF = REPO_ROOT / "infra" / "modules" / "glue_ml_job" / "variables.tf"


def test_iam_glue_scopes_models_prefix_without_wildcards() -> None:
    text = IAM_GLUE_TF.read_text(encoding="utf-8")
    assert '"models/*"' in text
    assert '"${var.data_lake_bucket_arn}/models/*"' in text
    assert not re.search(r'actions\s*=\s*\[[^\]]*"\*"', text)
    assert not re.search(r'actions\s*=\s*\[[^\]]*:\*"', text)


def test_glue_ml_job_bundles_taxi_ml_and_taxi_features_with_guardrails() -> None:
    main_tf = GLUE_ML_MAIN_TF.read_text(encoding="utf-8")
    vars_tf = GLUE_ML_VARS_TF.read_text(encoding="utf-8")

    assert 'glue_version      = "5.0"' in main_tf
    assert '"--datalake-formats"                 = "iceberg"' in main_tf
    assert 'server_side_encryption = "AES256"' in main_tf
    assert 'filename = "taxi_ml/${source.value}"' in main_tf
    assert 'filename = "taxi_features/${source.value}"' in main_tf
    assert "max_retries       = 0" in main_tf
    assert 'resource "aws_glue_job" "ml_train"' in main_tf
    assert "lightgbm==4.5.0,xgboost==2.1.3" in main_tf
    assert "mlflow-skinny==2.19.0" in main_tf
    assert '"--mlflow-s3-prefix"' in main_tf
    assert 'contains(["G.1X", "G.2X"], var.worker_type)' in vars_tf
    assert 'contains(["G.1X", "G.2X"], var.train_worker_type)' in vars_tf
    assert "var.number_of_workers >= 2 && var.number_of_workers <= 4" in vars_tf
    assert (
        "var.train_number_of_workers >= 2 && var.train_number_of_workers <= 4"
        in vars_tf
    )
