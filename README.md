# NYC Yellow Taxi Data Pipeline & Fare Prediction

An end-to-end **NYC Yellow Taxi Medallion Lakehouse on AWS** (Apache Iceberg + Step Functions + Athena BI marts) paired with a reproducible **AWS Glue 5.0 ML pipeline** (LightGBM/XGBoost + CQR + serverless MLflow + S3 Model Registry) and a containerized **FastAPI + React/Leaflet** real-time fare prediction service.

![Python](https://img.shields.io/badge/Python-3.11-blue.svg)
![uv](https://img.shields.io/badge/uv-workspace-6E40C9.svg)
![AWS](https://img.shields.io/badge/AWS-S3%20%7C%20Glue%205.0%20%7C%20Athena%20v3-orange.svg)
![Iceberg](https://img.shields.io/badge/Apache%20Iceberg-v2-3B82F6.svg)
![Terraform](https://img.shields.io/badge/Terraform-IaC-7B42BC.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-%3E%3D0.115.0-009688.svg)
![React](https://img.shields.io/badge/React-18.3-61DAFB.svg)
![Docker](https://img.shields.io/badge/Docker-Multi--stage-2496ED.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## Overview

This project processes 4 months of NYC TLC Yellow Taxi trip records (`2015-01`, `2016-01`, `2016-02`, `2016-03`) end-to-end on AWS under a **$10/month** dev budget: **`47,248,845` raw Bronze rows (`6.9 GiB`)** → **`46,131,658` clean Silver & Gold Iceberg trips (`$715.08M` total revenue)** (`1,117,187` / `2.36%` quarantined by Silver DQ) → **`45,945,291` Tier-1 (`45,701,495` Tier-2 clean) ML rows** in `taxi_gold.mart_ml_trip_features`.

- **Medallion Lakehouse (`Bronze` → `Silver` → `Gold`):** Immutable raw TLC CSVs feed Glue 5.0 PySpark jobs that write cleaned/quarantined Apache Iceberg tables (`taxi_silver`) and an idempotent Star Schema v2 (`taxi_gold`).
- **Event-Driven Orchestration & Cost-Bounded BI:** EventBridge + Step Functions (`taxi-dev-etl`, `taxi-dev-etl-backfill`, weekly `taxi-dev-iceberg-maintenance`) orchestrate ETL, DQ gating, and Athena v3 (`taxi-dev-bi`, 10 GiB cap) across 4 Iceberg marts for Power BI Import mode.
- **Reproducible ML & S3 Model Registry:** Shared zero-dependency `src/taxi_features/` enforces 31-feature train/serve parity across AWS Glue 5.0 preprocessing/training, LightGBM/XGBoost/CQR benchmarking, serverless MLflow tracking on S3, and versioned S3 model registry artifacts (`models/fare/v1/`).
- **CI-Enforced Contracts:** All 5 pipeline boundaries (Bronze CSV, Silver Iceberg + DQ rules, Gold Star Schema v2, EventBridge/Glue JSON Schemas, ML features/manifest + FastAPI OpenAPI v1) are versioned under [contracts/](contracts/README.md) and validated on every PR.
- **Real-Time Fare Inference:** A multi-stage Dockerized FastAPI + React/Leaflet web app loads the champion model from S3 at startup, computes OSRM road routes, and predicts `fare_amount` (USD).

> **Deep-dive documentation:**
> [Architecture Overview & ADRs](docs/architecture/overview.md) ·
> [Data Dictionary](docs/data-dictionary.md) ·
> [BI & Power BI Guide](docs/bi/powerbi-athena-guide.md) ·
> [Athena Cost & Maintenance](docs/bi/athena-cost-and-maintenance.md) ·
> [ML Problem & Serving](docs/ml/problem-and-serving.md) ·
> [ML Benchmark Report](docs/ml/benchmark-phase6.md) ·
> [Contracts](contracts/README.md) ·
> [Contributing](CONTRIBUTING.md)

---

## Data Scale & Processing Funnel

Verified across live S3 Bronze files, Silver DQ reports (`silver/_dq_reports/*.json`), Athena reconciliation (`taxi-dev-bi`), and AWS Glue 5.0 ML preparation (`taxi-dev-ml-prepare`):

| Month | Bronze Rows (Size) | Silver / Gold Clean Trips | Silver Rejected (`<= 5%` gate) | Gold Total Revenue (USD) |
|---|---:|---:|---:|---:|
| `2015-01` | 12,748,986 (`1.8 GiB`) | 12,413,563 | 335,423 (`2.63%`) | $186,889,682.40 |
| `2016-01` | 10,906,858 (`1.6 GiB`) | 10,656,564 | 250,294 (`2.29%`) | $165,750,719.15 |
| `2016-02` | 11,382,049 (`1.7 GiB`) | 11,122,203 | 259,846 (`2.28%`) | $172,334,616.06 |
| `2016-03` | 12,210,952 (`1.8 GiB`) | 11,939,328 | 271,624 (`2.22%`) | $190,109,298.54 |
| **Total** | **47,248,845 (`6.9 GiB`)** | **46,131,658 (`97.64%`)** | **1,117,187 (`2.36%`)** | **$715,084,316.15** |

*(Credit-card tip rate: **`21.34%`** across all 4 months; reconciliation parity diff = `0` rows / `$0.00`.)*

- **BI Analytics Marts (4 Iceberg tables):** `mart_daily_kpi` (`122` rows), `mart_hourly_demand` (`416,527` rows), `mart_payment_mix` (`34` rows), `mart_rate_code_mix` (`56` rows) — full Power BI Import refresh scans **`1.047 MiB`** (~`$0.000005`), and weekly `OPTIMIZE` + `VACUUM` scans **`232.92 MiB`** (~`$0.0011/week`).
- **ML Feature Mart (`taxi_gold.mart_ml_trip_features`):** `46,131,658` Gold rows → **`45,945,291`** Tier-1 valid (`99.60%`) → **`45,701,495`** Tier-2 clean (`99.07%`); all PSI drift checks `< 0.003` (`stable`) across the 11-month gap (`2015-01` vs `2016-01..02`) and test shift (`2016-03`).
- **Stratified Temporal Parquet Splits:** `train = 2,506,120` (`2015-01`, `2016-01`, `2016-02-01..14`), `val = 501,005` (`2016-02-15..29`), `test_clean = 502,075` & `test_full_valid = 502,180` (`2016-03-01..31`).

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
    GI --> MLP["Glue 5.0: ml-prepare<br/>(mart_ml_trip_features)"]
    MLP --> MLT["Glue 5.0: ml-train<br/>(LightGBM/XGBoost/CQR + MLflow S3)"]
    MLT --> REG[("S3 Model Registry<br/>models/fare/v1/")]
    REG --> APP["FastAPI + React/Leaflet<br/>(OSRM + 31-feature parity)"]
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
uv run ruff check . && uv run ruff format --check .
uv run python -m pytest -m "not spark"
uv run python -m pytest -m contract

# 3. Run the FastAPI inference backend locally
#    (loads S3 Model Registry v1 when MODEL_REGISTRY_S3_URI is set; falls back to local artifacts offline)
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
│   ├── ml/                   # ML problem/serving spec & AWS Glue Phase 6 benchmark report
│   └── data-dictionary.md    # Table catalog, grain, PK/FKs & canonical BI metrics
├── inference/                # FastAPI backend + React/Leaflet frontend (`taxi-inference`)
├── infra/                    # Terraform modules, envs/dev & Step Functions ASL definitions
├── notebooks/                # Historical EDA & local prototyping notebooks
├── scripts/                  # Developer & CI utilities (run_athena_marts, export_openapi, verify_bronze, validate_asl)
├── seeds/                    # Static Gold dimension CSV seeds
├── sql/                      # Athena views, Iceberg mart DDLs/inserts & maintenance SQL
├── src/
│   ├── taxi_etl/             # Bronze→Silver & Silver→Gold Apache Iceberg PySpark ETL package
│   ├── taxi_features/        # Shared zero-dependency 31-feature contract package (scalar/Pandas/Spark)
│   └── taxi_ml/              # ML preprocessing, benchmark, MLflow S3 tracking & S3 model registry
├── tests/
│   ├── contracts/            # Automated contract, ASL, IAM & doc-link tests (`pytest -m contract`)
│   ├── etl/                  # Unit & local PySpark/Iceberg ETL tests
│   ├── features/             # Scalar/Pandas/Spark feature parity tests
│   └── ml/                   # Preprocessing, benchmark, CQR, MLflow & registry tests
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
| **Shared Feature Engineering (`taxi-features`)** | `src/taxi_features/`, `contracts/ml/fare_features_v3.yaml` | Active (31 features, scalar/Pandas/Spark parity) |
| **ML Training, MLflow & S3 Model Registry** | `src/taxi_ml/`, `infra/modules/glue_ml_job/` | Active (Glue 5.0 `taxi-dev-ml-prepare` & `taxi-dev-ml-train`, serverless MLflow S3, registry `v1`) |
| **Local Prototyping & Baseline ML** | `notebooks/bronze-to-silver.ipynb`, `notebooks/silver-to-gold.ipynb`, `notebooks/machine-learning.ipynb` | Historical archive (outputs preserved) |
| **Inference API & Web UI** | `inference/backend/`, `inference/frontend/`, `inference/tests/` | Active (FastAPI startup loading from S3 registry `v1`, `taxi_features` v3 parity, `model_version`/`model_source` on `/api/v1/health`) |
| **Contracts & Validation** | `contracts/`, `scripts/`, `tests/contracts/` | Enforced in CI on every PR |

---

## ML Results & Benchmarks

Verified from live **AWS Glue 5.0** runs (`taxi-dev-ml-prepare` & `taxi-dev-ml-train`) on [contracts/ml/fare_features_v3.yaml](contracts/ml/fare_features_v3.yaml) (31 features: 7 raw + 24 engineered, zero post-trip leakage), strict temporal splitting (`train`: `2015-01`, `2016-01`, `2016-02-01..14`; `val`: `2016-02-15..29`; `test`: `2016-03-01..31`), and `2015-01` sample weight `w=1.0`. Champion selection uses `val.rmse` strictly:

| Model | Val RMSE | Test Clean RMSE | Test Clean MAE | Test Clean R² | Test Full Valid RMSE |
|---|---:|---:|---:|---:|---:|
| `heuristic_tariff` | 4.1281 | 4.2539 | 2.7298 | 0.8354 | 4.3560 |
| `huber_log1p` *(linear)* | 25.8344 | 26.0194 | 3.4917 | -5.1577 | 27.1063 |
| `lgbm_huber` | 1.9308 | 1.9939 | **0.9750** | 0.9638 | 2.1585 |
| `xgb_hist_log1p` | 1.8552 | 1.8881 | 1.0003 | 0.9676 | **2.0575** |
| **`lgbm_log1p_l2` (Champion)** | **1.8548** | **1.8841** | 1.0012 | **0.9677** | 2.0622 |

- **Segment Performance (`lgbm_log1p_l2` on `test_clean`):** `Standard Rate` (`488,784` rows, `97.4%`) achieves **RMSE `$1.5139` / MAE `$0.9605` / R² `0.9643`** — outperforming the legacy random-split notebook GBR (`RMSE $1.5578 / MAE $1.1025 / R² 0.8084`). Metered/flat-rate trips (`99.84%`) achieve **RMSE `$1.5799`**, whereas just `817` `Negotiated Fare` trips (`0.16%`) have RMSE `$25.4961` and lift overall RMSE to `$1.8841`.
- **Feature & Gap Ablations (`val` RMSE):** `core_10` (`$2.2189`) → `core_plus_temporal_16` (`$2.0806`) → **`full_v3_31` (`$2.0178`)**; retaining `2015-01` at `w=1.0` (`$2.0178`) outperformed `w=0.5` (`$2.0230`) and 2016-only `w=0.0` (`$2.0619`).
- **Uncertainty Intervals (LightGBM Quantiles `p10`/`p50`/`p90` + CQR, target `80%`):** **`79.33%` coverage** on `test_clean` (`79.25%` on `test_full_valid`), **`$2.60` median width**, and **`0.00%` crossing rate**.
- **OSRM Sensitivity & Reproducible Lineage:** `±5%` OSRM distance perturbation shifts RMSE by only ~`3–4%`. The champion artifact (`12.3 MB`) is tracked in serverless MLflow on S3 (`run_id: 86dee8c7035846e29a92789c00679247`), tied to Iceberg `snapshot_id: 3648004426419066954`, and served from `s3://taxi-dev-lake-472125991652/models/fare/v1/`.

*Historical notebook baseline (`notebooks/machine-learning.ipynb`, 5% random split): Gradient Boosting achieved RMSE `$1.5578` / MAE `$1.1025` / R² `0.8084`.* See [docs/ml/benchmark-phase6.md](docs/ml/benchmark-phase6.md) for the full report and [docs/ml/problem-and-serving.md](docs/ml/problem-and-serving.md) for serving details.

---

## Author

**An Le**
[![GitHub](https://img.shields.io/badge/GitHub-@Le--AnV-181717?style=flat-square&logo=github)](https://github.com/Le-AnV)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-An%20Le-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/an-le-van-87b267371/)
