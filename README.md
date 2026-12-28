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
> [BI & Power BI Guide](docs/bi/powerbi-athena-guide.md) ·
> [ML Problem & Serving](docs/ml/problem-and-serving.md) ·
> [Contracts](contracts/README.md) ·
> [Contributing](CONTRIBUTING.md)

---

## Architecture

```mermaid
flowchart LR
    S3B[("S3 Bronze<br/>raw CSV/Parquet")] -- "Object Created" --> EB["EventBridge Rule<br/>taxi-dev-bronze-ingest"]
    EB --> SFN

    subgraph SFN["Step Functions: taxi-etl (Standard)"]
        direction TB
        P["ParseEvent<br/>(ASL intrinsics)"] --> G1["Glue 5.0: BronzeToSilver<br/>(.sync + Retry/Catch)"]
        G1 --> R["ReadDQReport<br/>(S3 getObject)"]
        R --> DQ{"DataQualityGate<br/>(passed == true?)"}
        DQ -- yes --> G2["Glue 5.0: SilverToGold<br/>(.sync + BATCH_MONTHS)"]
        DQ -- no --> FAIL["NotifyFailure (SNS)<br/>→ PipelineFailed"]
        G2 --> BM["Athena: BuildMarts<br/>(view + 4 parallel marts)"]
        BM --> OK["NotifySuccess (SNS)"]
    end

    BF["Backfill State Machine<br/>(Distributed Map, Max=1)"] -. "reprocess" .-> SFN
    MT["Weekly Maintenance<br/>(OPTIMIZE + VACUUM)"] -. "Sunday 03:00 UTC" .-> ATH
    G1 --> SI[("Silver Iceberg<br/>trips_clean + trips_rejected")]
    G2 --> GI[("Gold Iceberg<br/>Star Schema v2 + marts")]
    BM --> ATH["Athena Workgroup<br/>taxi-dev-bi (10 GiB cap)"]
    GI --> ATH
    ATH --> PBI["Power BI<br/>(ODBC Import mode)"]
    SFN -. "ExecutionsFailed / Glue state" .-> CW["CloudWatch Alarms<br/>& SNS Alerts"]
```

*Terraform-managed event-driven orchestration (`infra/modules/orchestration/`, `infra/statemachine/`). Zero Lambda triggers — see [docs/architecture/overview.md](docs/architecture/overview.md) and [ADR 0004](docs/architecture/adr/0004-step-functions-over-lambda.md). For the historical v1 diagram, see [docs/assets/aws_data_pipeline_architecture.png](docs/assets/aws_data_pipeline_architecture.png).*

### Gold Layer Star Schema

```mermaid
erDiagram
    fact_trips }o--|| dim_date : "pickup_date_key / dropoff_date_key"
    fact_trips }o--|| dim_time : "pickup_time_key"
    fact_trips }o--|| dim_location : "pickup_location_key / dropoff_location_key"
    fact_trips }o--|| dim_vendor : "vendor_key"
    fact_trips }o--|| dim_payment_type : "payment_type_key"
    fact_trips }o--|| dim_rate_code : "rate_code_key"

    fact_trips {
        string trip_id PK "SHA-256 hash (9 inputs)"
        int pickup_date_key FK
        int dropoff_date_key FK
        int pickup_time_key FK
        bigint pickup_location_key FK
        bigint dropoff_location_key FK
        int vendor_key FK
        int payment_type_key FK
        int rate_code_key FK
        string store_and_fwd_flag
        timestamp pickup_datetime "Partition months()"
        timestamp dropoff_datetime
        int passenger_count
        double trip_distance_miles
        double duration_minutes
        double fare_amount
        double extra_amount
        double mta_tax_amount
        double tip_amount
        double tolls_amount
        double improvement_surcharge
        double total_amount
        double pickup_latitude
        double pickup_longitude
        double dropoff_latitude
        double dropoff_longitude
        string batch_id
        string source_file
        timestamp ingested_at
    }

    dim_date {
        int date_key PK "YYYYMMDD (-1 Unknown)"
        date full_date
        int year
        int quarter
        int month
        string month_name
        int day
        int day_of_week "ISO 1=Mon..7=Sun"
        string day_name
        boolean is_weekend
        boolean is_us_holiday
    }

    dim_time {
        int time_key PK "HHMM (-1 Unknown)"
        int hour_24
        int minute_of_hour
        string time_of_day_bucket
        boolean is_rush_hour_window
    }

    dim_location {
        bigint location_key PK "500m grid (-1 Unknown)"
        double grid_lat
        double grid_lon
        string zone_name
        string borough
    }

    dim_vendor {
        int vendor_key PK "-1 Unknown"
        string vendor_name
    }

    dim_payment_type {
        int payment_type_key PK "-1 Unknown"
        string payment_name
    }

    dim_rate_code {
        int rate_code_key PK "-1 Unknown"
        string rate_code_name
    }
```

*Star Schema v2 on Apache Iceberg (`taxi_gold`, implemented in `src/taxi_etl/silver_to_gold/` and enforced by [contracts/gold/star_schema_v2.yaml](contracts/gold/star_schema_v2.yaml)). For the historical v1 diagram, see [docs/assets/gold_star_schema.png](docs/assets/gold_star_schema.png).*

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
│   ├── bi/                   # Athena BI cost benchmarks, maintenance & Power BI Import guide
│   ├── ml/                   # Consolidated ML problem definition & serving spec
│   └── data-dictionary.md    # Table catalog, grain, PK/FKs & canonical BI metrics
├── inference/                # FastAPI backend + React/Leaflet frontend (`taxi-inference`)
├── infra/                    # Terraform modules, envs/dev & Step Functions ASL definitions
├── notebooks/                # Historical EDA & local prototyping notebooks
├── scripts/                  # Developer & CI utilities (export_openapi, verify_bronze, validate_asl)
├── seeds/                    # Static Gold dimension CSV seeds
├── sql/                      # Athena views, Iceberg mart DDLs/inserts & maintenance SQL
├── src/
│   └── taxi_etl/             # Bronze→Silver & Silver→Gold Apache Iceberg PySpark ETL package
├── tests/
│   ├── contracts/            # Automated contract, ASL, IAM & doc-link tests (`pytest -m contract`)
│   └── etl/                  # Unit & local PySpark/Iceberg ETL tests
├── CONTRIBUTING.md
├── pyproject.toml            # uv workspace, dependency groups, ruff & pytest config
└── uv.lock
```

### Module Mapping

| Stage | Location | Status |
|---|---|---|
| **Bronze → Silver Iceberg ETL** | `src/taxi_etl/bronze_to_silver/`, `infra/modules/glue_silver_job/` | Active (Glue 5.0 + Apache Iceberg) |
| **Silver → Gold Star Schema v2** | `src/taxi_etl/silver_to_gold/`, `seeds/`, `infra/modules/glue_gold_job/` | Active (Glue 5.0 + Iceberg `MERGE INTO`) |
| **Event-Driven Orchestration** | `infra/statemachine/`, `infra/modules/orchestration/` | Active (EventBridge + Step Functions + SNS; legacy Lambdas retired) |
| **Athena BI, Analytics Marts & Maintenance** | `sql/athena/`, `infra/modules/athena_bi/`, `docs/bi/` | Active (Athena Engine v3 `taxi-dev-bi`, 4 Iceberg marts, weekly `OPTIMIZE`/`VACUUM`, Power BI Import guide) |
| **Local Prototyping & Baseline ML** | `notebooks/bronze-to-silver.ipynb`, `notebooks/silver-to-gold.ipynb`, `notebooks/machine-learning.ipynb` | Historical archive (outputs preserved) |
| **Inference API & Web UI** | `inference/backend/`, `inference/frontend/`, `inference/tests/` | Active (`uv` workspace member `taxi-inference`) |
| **Contracts & Validation** | `contracts/`, `scripts/`, `tests/contracts/` | Enforced in CI on every PR |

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
