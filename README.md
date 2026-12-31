# NYC Yellow Taxi Medallion Lakehouse & Fare/ETA Prediction

An end-to-end **NYC Yellow Taxi Medallion Lakehouse on AWS** (Apache Iceberg + Step Functions + Athena BI marts) paired with a reproducible **AWS Glue 5.0 ML pipeline** (LightGBM/XGBoost + CQR + serverless MLflow + S3 Model Registry) and a containerized **FastAPI + React/Leaflet** real-time fare prediction service.

![Python](https://img.shields.io/badge/Python-3.11-blue.svg)
![uv](https://img.shields.io/badge/uv-workspace-6E40C9.svg)
![AWS](https://img.shields.io/badge/AWS-S3%20%7C%20Glue%205.0%20%7C%20Athena%20v3-orange.svg)
![Iceberg](https://img.shields.io/badge/Apache%20Iceberg-v2-3B82F6.svg)
![Terraform](https://img.shields.io/badge/Terraform-IaC-7B42BC.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-%3E%3D0.115.0-009688.svg)
![React](https://img.shields.io/badge/React-19.3-61DAFB.svg)
![Docker](https://img.shields.io/badge/Docker-Multi--stage-2496ED.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## Overview

This project processes 4 months of NYC TLC Yellow Taxi trip records (`2015-01`, `2016-01`, `2016-02`, `2016-03`) end-to-end on AWS under a **$10/month** dev budget: **`47,248,845` raw Bronze rows (`6.9 GiB`)** → **`46,131,658` clean Silver & Gold Iceberg trips (`$715.08M` total revenue)** (`1,117,187` / `2.36%` quarantined by Silver DQ) → **`45,945,291` Tier-1 (`45,701,495` Tier-2 clean) ML rows** in `taxi_gold.mart_ml_trip_features`.

- **Medallion Lakehouse (`Bronze` → `Silver` → `Gold`):** Immutable raw TLC CSVs feed Glue 5.0 PySpark jobs that write cleaned/quarantined Apache Iceberg tables (`taxi_silver`) and an idempotent Star Schema v2 (`taxi_gold`).
- **Event-Driven Orchestration & Cost-Bounded BI:** EventBridge + Step Functions (`taxi-dev-etl`, `taxi-dev-etl-backfill`, weekly `taxi-dev-iceberg-maintenance`) orchestrate ETL, DQ gating, and Athena v3 (`taxi-dev-bi`, 10 GiB cap) across 4 BI Iceberg marts (`mart_daily_kpi`, `mart_hourly_demand`, `mart_payment_mix`, `mart_rate_code_mix`) plus 1 Phase 7 anomaly mart (`mart_fare_anomaly`) for Power BI Import mode.
- **Reproducible ML & S3 Model Registry (Phases 6–7):** Shared zero-dependency `src/taxi_features/` enforces 31-feature train/serve parity across AWS Glue 5.0 preprocessing/training, **Fare** (`lgbm_log1p_l2` + 80% CQR `quantiles.joblib`), **ETA** (`xgb_eta_hist_log1p`), **Hourly Grid Demand** (`lgbm_demand_log1p_l2`), **Fare Anomalies** (`32,008 / 1.5M`), **Monthly PSI Drift** (`36/36 stable`), serverless MLflow on S3, and versioned S3 registry artifacts (`models/fare/v1/`, `models/eta/v1/`).
- **CI-Enforced Contracts:** All 5 pipeline boundaries (Bronze CSV, Silver Iceberg + DQ rules, Gold Star Schema v2, EventBridge/Glue JSON Schemas, ML features/manifest + FastAPI OpenAPI v1) are versioned under [contracts/](contracts/README.md) and validated on every PR.
- **Real-Time Fare & ETA Inference:** A multi-stage Dockerized FastAPI + React 19/Leaflet web app (**NYC Medallion Floating UI**) loads Fare, 80% CQR quantiles, and ETA models from S3 at startup, computes OSRM road routes, and predicts fare + confidence range + ETA.

> **Data Source:** [NYC Yellow Taxi Trip Data on Kaggle (Elemento)](https://www.kaggle.com/datasets/elemento/nyc-yellow-taxi-trip-data) (`2015-01`, `2016-01`, `2016-02`, `2016-03`; 4 CSVs with pickup/dropoff lat/lon) · Upstream: [NYC TLC Trip Record Data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page).

> **Deep-dive documentation:**
> [Architecture Overview & ADRs](docs/architecture/overview.md) ·
> [Data Dictionary](docs/data-dictionary.md) ·
> [BI & Power BI Guide](docs/bi/powerbi-athena-guide.md) ·
> [Athena Cost & Maintenance](docs/bi/athena-cost-and-maintenance.md) ·
> [ML Problem & Serving](docs/ml/problem-and-serving.md) ·
> [ML Benchmark (Phase 6)](docs/ml/benchmark-phase6.md) ·
> [ML Extensions (Phase 7)](docs/ml/extensions-phase7.md) ·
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

- **BI & Anomaly Analytics Marts (4 BI Iceberg marts + 1 Phase 7 anomaly mart):** `mart_daily_kpi` (`122` rows), `mart_hourly_demand` (`416,527` rows), `mart_payment_mix` (`34` rows), `mart_rate_code_mix` (`56` rows), and `mart_fare_anomaly` (`32,008` flagged anomalies / `1.5M` scored). Full Power BI Import refresh of the 4 BI marts scans **`1.047 MiB`** (~`$0.000005`), and weekly `OPTIMIZE` + `VACUUM` scans **`232.92 MiB`** (~`$0.0011/week`).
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
    MLT --> REG[("S3 Model Registry<br/>fare/v1 + quantiles + eta/v1")]
    REG --> APP["FastAPI + React 19/Leaflet<br/>(OSRM + Fare + CQR + ETA)"]
    SFN -. "ExecutionsFailed / Glue state" .-> CW["CloudWatch Alarms<br/>& SNS Alerts"]
```

*Terraform-managed event-driven orchestration (`infra/modules/orchestration/`, `infra/statemachine/`). Zero Lambda triggers — see [docs/architecture/overview.md](docs/architecture/overview.md) and [ADR 0004](docs/architecture/adr/0004-step-functions-over-lambda.md). For the historical v1 diagram, see [docs/assets/aws_data_pipeline_architecture_v1.png](docs/assets/aws_data_pipeline_architecture_v1.png).*

### Gold Layer Star Schema

![Gold Layer Star Schema v2](docs/assets/gold_star_schema_v2.png)

*Star Schema v2 on Apache Iceberg (`taxi_gold`, implemented in `src/taxi_etl/silver_to_gold/` and enforced by [contracts/gold/star_schema_v2.yaml](contracts/gold/star_schema_v2.yaml)). For the historical v1 diagram, see [docs/assets/gold_star_schema_v1.png](docs/assets/gold_star_schema_v1.png).*

### Live Inference UI

![NYC Taxi Fare and ETA Prediction Web UI](docs/assets/inference_web_ui.png)

*Redesigned NYC Medallion Floating UI (`inference/frontend/`) with keyless OpenStreetMap tiles locked to North America / NYC bounds, smooth fractional zoom dock, collapsible panel, 80% CQR interval bar, ETA, and live S3 model registry badge. For the historical v1 EC2 deployment diagram, see [docs/assets/aws_deployment_architecture_v1.png](docs/assets/aws_deployment_architecture_v1.png).*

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
docker run --rm -p 8000:8000 \
  -e MODEL_REGISTRY_S3_URI=s3://<bucket>/models/fare \
  -e MODEL_VERSION=v1 \
  -e ETA_MODEL_REGISTRY_S3_URI=s3://<bucket>/models/eta \
  -e ETA_MODEL_VERSION=v1 \
  -e AWS_REGION=us-east-1 \
  nyc-taxi-inference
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
│   ├── ml/                   # ML problem/serving spec, Phase 6 benchmark & Phase 7 extensions reports
│   └── data-dictionary.md    # Table catalog, grain, PK/FKs & canonical BI metrics
├── inference/                # FastAPI backend + React/Leaflet frontend (`taxi-inference`)
├── infra/                    # Terraform modules, envs/dev & Step Functions ASL definitions
├── notebooks/                # Executed v2 EDA, DQ, drift & ML diagnostic notebooks (live S3 outputs)
├── scripts/                  # CLI utilities (run_athena_marts, run_fare_anomaly_mart, run_monthly_psi_drift, export_openapi, validate_asl, verify_bronze)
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
| **Athena BI, Analytics Marts & Maintenance** | `sql/athena/`, `infra/modules/athena_bi/`, `docs/bi/` | Active (Athena Engine v3 `taxi-dev-bi`, 4 BI Iceberg marts + 1 Phase 7 anomaly mart: `mart_fare_anomaly`, weekly `OPTIMIZE`/`VACUUM`, Power BI Import guide) |
| **Shared Feature Engineering (`taxi-features`)** | `src/taxi_features/`, `contracts/ml/fare_features_v3.yaml` | Active (31 features, scalar/Pandas/Spark parity) |
| **ML Training, MLflow & S3 Model Registry** | `src/taxi_ml/`, `infra/modules/glue_ml_job/` | Active (Glue 5.0 `taxi-dev-ml-prepare` & `taxi-dev-ml-train`, serverless MLflow S3, `models/fare/v1/` + CQR quantiles & `models/eta/v1/`) |
| **Visual Analytics & Diagnostics (v2 Notebooks)** | `notebooks/01_lakehouse_eda_and_dq_v2.ipynb`, `notebooks/02_ml_benchmark_and_diagnostics_v2.ipynb` | Active (executed against live S3 reports, embedded charts) |
| **Inference API & Web UI** | `inference/backend/`, `inference/frontend/`, `inference/tests/` | Active (FastAPI serves Fare + 80% CQR + ETA from S3 registry `v1`; React 19 + Leaflet Floating Medallion UI) |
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

*Historical v1 baseline (random 5% split, replaced by v2 notebooks & Glue 5.0 pipeline): Gradient Boosting achieved RMSE `$1.5578` / MAE `$1.1025` / R² `0.8084`.* See [docs/ml/benchmark-phase6.md](docs/ml/benchmark-phase6.md) for the full Phase 6 report, [docs/ml/extensions-phase7.md](docs/ml/extensions-phase7.md) for Phase 7 extensions, and [docs/ml/problem-and-serving.md](docs/ml/problem-and-serving.md) for serving details.

### Phase 7 ML Extensions & Drift Monitoring

| Extension | Champion / Method | Live AWS Result | Artifact / Table |
|---|---|---|---|
| **Trip ETA (`duration_minutes`)** | `xgb_eta_hist_log1p` | `test_clean` RMSE **`4.0486 min`** / MAE **`2.3955 min`** / R² **`0.8512`**; CQR **`79.22%`** coverage | `models/eta/v1/` (served live) |
| **Hourly Grid Demand** | `lgbm_demand_log1p_l2` | `test` RMSE **`13.9081`** / MAE `4.4764` / R² **`0.9596`** (beats seasonal baseline `14.0925`) | `models/demand_benchmarks/latest/` |
| **Fare Anomaly Detection** | Per-rate-code residual z-score + IsolationForest | **`32,008`** flagged / `1,500,000` scored (`2.13%`) | `taxi_gold.mart_fare_anomaly` |
| **Monthly PSI Drift** | Single-scan Athena v3 `UNNEST` (9 features × 4 months) | **`36/36 stable`** (max PSI `0.008272`, scan `$0.0233`) | `models/ml_reports/psi_drift/latest.json` |

---

## Author

**An Le**
[![GitHub](https://img.shields.io/badge/GitHub-@Le--AnV-181717?style=flat-square&logo=github)](https://github.com/Le-AnV)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-An%20Le-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/an-le-van-87b267371/)
