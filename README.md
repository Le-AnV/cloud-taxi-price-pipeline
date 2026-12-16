# NYC Yellow Taxi Data Pipeline & Fare Prediction

An end-to-end **NYC Yellow Taxi Medallion Data Pipeline on AWS** paired with an offline regression modeling workflow and a containerized **FastAPI + React** real-time fare prediction service.

![Python](https://img.shields.io/badge/Python-3.11-blue.svg)
![uv](https://img.shields.io/badge/uv-workspace-6E40C9.svg)
![AWS](https://img.shields.io/badge/AWS-S3%20%7C%20Glue%20%7C%20Athena-orange.svg)
![PySpark](https://img.shields.io/badge/Apache%20Spark-PySpark%203.5-E25A1C.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-%3E%3D0.115.0-009688.svg)
![React](https://img.shields.io/badge/React-18.3-61DAFB.svg)
![Docker](https://img.shields.io/badge/Docker-Multi--stage-2496ED.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## Overview

Processing multi-million-row NYC TLC Yellow Taxi trip datasets (`11,382,048` rows in a single-month `2016-02` Silver sample; `47,248,456` rows across 4 source months in Gold `fact_trips`) requires distributed cloud ETL, explicit schema contracts, and reproducible serving:

- **Medallion Architecture (`Bronze` → `Silver` → `Gold`):** Separates immutable raw TLC CSVs (`2015-01`, `2016-01`, `2016-02`, `2016-03`) from cleaned/quarantined Iceberg tables and an analytics-ready Star Schema v2.
- **CI-Enforced Contracts:** All 5 pipeline boundaries (Bronze CSV, Silver Iceberg + DQ rules, Gold Star Schema v2, EventBridge/Glue JSON Schemas, ML features + FastAPI OpenAPI v1) are versioned under [contracts/](contracts/README.md) and validated on every PR.
- **Real-Time Fare Inference:** A multi-stage Dockerized FastAPI + React/Leaflet web app computes OSRM road routes and predicts `fare_amount` (USD).

> **Deep-dive documentation:**
> [Architecture Overview & ADRs](docs/architecture/overview.md) ·
> [Data Dictionary](docs/data-dictionary.md) ·
> [ML Problem & Serving](docs/ml/problem-and-serving.md) ·
> [Contracts](contracts/README.md) ·
> [Contributing](CONTRIBUTING.md)

---

## Architecture

![AWS Serverless Data Pipeline Architecture](docs/assets/aws_data_pipeline_architecture.png)

*End-to-end AWS serverless Medallion data pipeline (S3, AWS Glue PySpark, Glue Data Catalog, Athena, Power BI, and ML consumption). See [docs/architecture/overview.md](docs/architecture/overview.md) for the target Step Functions + Apache Iceberg Lakehouse architecture and current-vs-target transition status.*

### Gold Layer Star Schema

![Gold Layer Star Schema](docs/assets/gold_star_schema.png)

*Current v1 Gold Star Schema; see [docs/data-dictionary.md](docs/data-dictionary.md) and [contracts/gold/star_schema_v2.yaml](contracts/gold/star_schema_v2.yaml) for the target Star Schema v2 specification.*

### Deployed Inference UI & Cloud Deployment

![Deployed NYC Taxi Fare Prediction Web UI](docs/assets/inference_web_ui.png)

![AWS Cloud Deployment Architecture](docs/assets/aws_deployment_architecture.png)

---

## Quickstart

All commands run from the repository root (`cloud-taxi-price-pipeline/`):

```bash
# 1. Bootstrap Python 3.11 environment (.venv) with uv
uv sync

# 2. Run lint, format check, and unit + contract tests
uv run ruff check .
uv run ruff format --check .
uv run pytest

# 3. Run the FastAPI inference backend locally
uv run --package taxi-inference uvicorn backend.app:app --reload --app-dir inference

# 4. Run the React + Leaflet frontend locally (second terminal)
cd inference/frontend && npm ci && npm run dev

# 5. Build and run the full-stack Docker container (from repo root)
docker build -f inference/Dockerfile -t nyc-taxi-inference .
docker run --rm -p 8000:8000 nyc-taxi-inference
```

See [inference/README.md](inference/README.md) and [CONTRIBUTING.md](CONTRIBUTING.md) for additional commands (`uv sync --group etl`, `uv sync --group ml`, `uv run pre-commit install`, `scripts/export_openapi.py`).

---

## Repository Map

```text
cloud-taxi-price-pipeline/
├── .github/                  # GitHub Actions CI, Dependabot, PR & Issue templates
├── contracts/                # Versioned data, event, ML feature & OpenAPI contracts (CI-enforced)
├── docs/                     # Unified project documentation (English)
│   ├── architecture/         # Target architecture overview & ADRs (0001–0004)
│   ├── assets/               # Architecture, schema, deployment & UI diagrams
│   ├── bi/                   # Athena + Power BI guide placeholder (Phase 5)
│   ├── ml/                   # Consolidated ML problem definition & serving spec
│   └── data-dictionary.md    # Table catalog, grain, PK/FKs & canonical BI metrics
├── inference/                # FastAPI backend + React/Leaflet frontend (`taxi-inference`)
├── notebooks/                # Historical EDA & local prototyping notebooks
├── scripts/                  # Developer utilities (e.g. export_openapi.py)
├── seeds/                    # Static Gold dimension CSV seeds placeholder (Phase 3)
├── sql/                      # Athena views & Iceberg mart SQL placeholder (Phase 5)
├── src/
│   ├── glue/                 # Legacy Glue PySpark scripts (replaced in Phase 2)
│   └── triggers_legacy/      # Legacy S3 Lambda triggers (removed in Phase 4)
├── tests/
│   └── contracts/            # Automated contract & doc-link tests (`pytest -m contract`)
├── CONTRIBUTING.md
├── pyproject.toml            # uv workspace, dependency groups, ruff & pytest config
└── uv.lock
```

### Module Mapping

| Stage | Location | Status |
|---|---|---|
| **Bronze → Silver / Silver → Gold (Legacy)** | `src/glue/etl_bronze_to_silver.py`, `src/glue/etl_silver_to_gold.py` | Replaced by `src/taxi_etl/` on Iceberg in Phases 2–3 |
| **S3 Event Triggers (Legacy)** | `src/triggers_legacy/bronze_to_silver_trigger.py`, `src/triggers_legacy/silver_to_gold_trigger.py` | Replaced by EventBridge + Step Functions in Phase 4 |
| **Local Prototyping & Baseline ML** | `notebooks/bronze-to-silver.ipynb`, `notebooks/silver-to-gold.ipynb`, `notebooks/machine-learning.ipynb` | Historical archive (outputs preserved) |
| **Inference API & Web UI** | `inference/backend/`, `inference/frontend/`, `inference/tests/` | Active (`uv` workspace member `taxi-inference`) |
| **Contracts & Validation** | `contracts/`, `scripts/export_openapi.py`, `tests/contracts/` | Enforced in CI on every PR |

---

## Baseline ML Benchmarks

Verified from `notebooks/machine-learning.ipynb` (20% test split of `1,886,177` sampled records from `47,248,456` Gold `fact_trips` rows):

| Model | MSE | RMSE (USD) | MAE (USD) | R² |
|---|---:|---:|---:|---:|
| **Gradient Boosting** (`n_estimators=100`, primary) | 2.426626 | 1.557763 | 1.102521 | 0.808409 |
| **Random Forest** (`n_estimators=100, max_depth=10, min_samples_leaf=2`) | 2.437806 | 1.561347 | 1.100569 | 0.807526 |
| **Linear Regression** (scaled numerics) | 2.678847 | 1.636718 | 1.167031 | 0.788495 |

See [docs/ml/problem-and-serving.md](docs/ml/problem-and-serving.md) for serving flow details and Phase 6 remediation items (feature parity, time-based split, MLflow, S3 model registry).

---

## Author

**An Le**
[![GitHub](https://img.shields.io/badge/GitHub-@Le--AnV-181717?style=flat-square&logo=github)](https://github.com/Le-AnV)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-An%20Le-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/an-le-van-87b267371/)
