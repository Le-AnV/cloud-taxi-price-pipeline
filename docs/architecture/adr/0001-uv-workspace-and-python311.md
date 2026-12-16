# ADR 0001: uv Workspace and Python 3.11

- **Status:** Accepted
- **Date:** 2026-12-15

## Context
The repository previously relied on an unpinned root `requirements.txt` and a loose `inference/requirements.txt` with no lockfile, while the Docker image ran Python 3.10 and local hosts could run Python 3.14 (which PySpark 3.5 does not support). Heavy ETL (`pyspark`) and ML (`jupyterlab`, `matplotlib`) packages were also mixed together without isolation.

## Decision
1. Adopt a **uv workspace** (`pyproject.toml` + `uv.lock`) with a virtual root project (`package = false`) and `inference/` (`taxi-inference`) as a workspace member. Phase 6 will add a shared feature package (`src/taxi_features`) as a second member.
2. Pin Python to **`>=3.11,<3.13`** (targeting **Python 3.11**) to match **AWS Glue 5.0 / PySpark 3.5** and update `inference/Dockerfile` to `python:3.11-slim`.
3. Use PEP 735 `[dependency-groups]` (`dev`, `etl`, `ml`) so CI lint/test jobs and the inference Docker image do not install Spark or notebook dependencies.
4. Standardize on `ruff` (lint + format), `pytest`, and `pre-commit` enforced in GitHub Actions.

## Consequences
- Fresh clones bootstrap deterministically with `uv sync && uv run pytest`.
- `awsglue` is intentionally excluded from `pyproject.toml` (supplied by the AWS Glue runtime; stubbed in unit tests).
- Existing local `.pkl` models trained under older environments may require retraining in Phase 6 if `scikit-learn` versions diverge.
