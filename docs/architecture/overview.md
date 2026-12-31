# Architecture Overview

This document describes the target **Medallion Lakehouse** architecture for the NYC Yellow Taxi pipeline and how the repository transitions from its legacy console-built setup to Terraform-managed, contract-enforced infrastructure.

## Target End-to-End Architecture

```mermaid
flowchart LR
    S3B[("S3 Bronze<br/>raw CSV, immutable")] -- "Object Created" --> EB["EventBridge"]
    EB --> SFN

    subgraph SFN["Step Functions: taxi-etl"]
        direction TB
        P["Parse event"] --> G1["Glue 5.0: bronze_to_silver"]
        G1 --> DQ{"Data quality gate"}
        DQ -- pass --> G2["Glue 5.0: silver_to_gold"]
        DQ -- fail --> N["SNS alert"]
        G2 --> M["Athena: build marts"]
        M --> OK["SNS success"]
    end

    G1 --> SI[("Silver (Iceberg)<br/>trips_clean + trips_rejected")]
    G2 --> GI[("Gold (Iceberg)<br/>Star Schema v2 + marts")]
    GI --> ATH["Athena workgroup (taxi-bi)"]
    ATH --> PBI["Power BI (ODBC Import)"]
    GI --> FEAT[("mart_ml_trip_features")]
    FEAT --> TRAIN["Train + MLflow"] --> REG[("S3 model registry")]
    REG --> API["FastAPI + React UI"]
```

## Layer Responsibilities

| Layer | Storage / Compute | Responsibility | Contract |
|---|---|---|---|
| **Bronze** | S3 (`bronze/yellow_tripdata/year=YYYY/month=MM/`) | Immutable raw TLC CSV files (4 files: `2015-01`, `2016-01`, `2016-02`, `2016-03`). | [yellow_tripdata_v1.yaml](../../contracts/bronze/yellow_tripdata_v1.yaml) |
| **Silver** | Glue 5.0 (PySpark 3.5) → Iceberg (`taxi_silver`) | Explicit schema read, lineage columns, deduplication, NYC validity rules, and quarantine (`trips_clean` + `trips_rejected`). | [trips_v1.yaml](../../contracts/silver/trips_v1.yaml) |
| **Gold** | Glue 5.0 → Iceberg (`taxi_gold`) | Star Schema v2 (`fact_trips` + 6 dimensions), `-1` unknown members, idempotent `MERGE INTO` loads. | [star_schema_v2.yaml](../../contracts/gold/star_schema_v2.yaml) |
| **Orchestration** | EventBridge + Step Functions + SNS | Event-driven `taxi-etl` workflow, DQ gating, retries/backoff, backfill Distributed Map, and failure alerts. | [s3_ingest_event.schema.json](../../contracts/events/s3_ingest_event.schema.json) |
| **BI & Analytics** | Amazon Athena (`taxi-bi`) → Power BI | Enriched SQL views and Iceberg marts queried under enforced scan limits; Power BI Import mode. | [data-dictionary.md](../data-dictionary.md) |
| **ML & Inference** | Glue 5.0 (LightGBM/XGBoost/CQR) + serverless MLflow (S3) + S3 Model Registry + FastAPI + React | Shared 31-feature logic (`taxi_features`), temporal split, versioned S3 model artifacts (`models/fare/v1/` + `quantiles.joblib` + `models/eta/v1/`), and real-time Fare, 80% CQR, and ETA prediction with OSRM routing. | [fare_features_v3.yaml](../../contracts/ml/fare_features_v3.yaml) |

## Implemented Architecture (Phases 1–7)

All 6 core phases plus Phase 7 ML extensions and UI/UX redesign are implemented, Terraform-managed, and verified live on AWS (`us-east-1`):

- **Data Lakehouse & Orchestration (Phases 1–4):** Terraform foundation, `src/taxi_etl/` Bronze-to-Silver & Silver-to-Gold Star Schema v2 on Apache Iceberg (`47,248,845` raw Bronze rows → `46,131,658` clean Silver & Gold trips), EventBridge S3 trigger, Step Functions `taxi-dev-etl` & `taxi-dev-etl-backfill` (Distributed Map), CloudWatch/Glue alarms, SNS alerts, and least-privilege IAM. Legacy Lambda/Glue scripts are retired.
- **Athena BI & Maintenance (Phase 5):** Athena Engine v3 workgroup (`taxi-dev-bi`, 10 GiB cap), `vw_trip_enriched`, 4 Iceberg analytics marts (`1.047 MiB` full Power BI Import refresh scan), weekly `taxi-dev-iceberg-maintenance` (`OPTIMIZE` + `VACUUM`), and Power BI Import guide.
- **ML Pipeline, Extensions & Online Serving (Phases 6–7):** Shared `src/taxi_features/` (31 features), Glue 5.0 `taxi-dev-ml-prepare` (`45,945,291` Tier-1 / `45,701,495` Tier-2 clean rows in `mart_ml_trip_features`) & `taxi-dev-ml-train` (Fare champion `lgbm_log1p_l2` + 80% CQR `quantiles.joblib`, ETA champion `xgb_eta_hist_log1p`, Hourly Demand champion `lgbm_demand_log1p_l2`, Fare Anomaly mart `taxi_gold.mart_fare_anomaly`), single-scan Athena Monthly PSI Drift (`36/36 stable`), serverless MLflow on S3, S3 Model Registry (`models/fare/v1/`, `models/eta/v1/`), and containerized FastAPI + React 19/Leaflet **NYC Medallion Floating UI** serving Fare, 80% CQR intervals, and ETA.
- **Executed Showcase Notebooks:** `notebooks/01_lakehouse_eda_and_dq_v2.ipynb` and `notebooks/02_ml_benchmark_and_diagnostics_v2.ipynb` render live S3 charts for DQ, EDA, PSI drift, multi-task benchmarks, CQR calibration, and anomalies.

## Security & Free-Tier Cost Guardrails

- **Storage & IAM:** Single Terraform-managed S3 data-lake bucket with SSE-S3 (`AES256` + bucket key), Block Public Access enabled, TLS-only bucket policy, and prefix-scoped Glue IAM roles. No KMS CMK or storage-class transitions for the 4-file dataset.
- **Compute & Query Limits:** Glue ETL jobs capped at `G.1X` with `2` workers; on-demand ML Glue jobs use `G.1X × 4` (`prepare`) and `G.2X × 2` (`train`) with short timeouts and `MaxConcurrentRuns=1`. Athena workgroup enforces per-query byte-scan limits; no Redshift or QuickSight.
- **Budget:** AWS Budgets alarm at **$10/month** (50% actual, 80% actual, 100% forecasted) in `us-east-1`; Phase 1 foundation targets **< $1/month**.

## Architecture Decision Records

- [ADR 0001 — uv Workspace and Python 3.11](adr/0001-uv-workspace-and-python311.md)
- [ADR 0002 — Single-Bucket Iceberg Lakehouse](adr/0002-single-bucket-iceberg-lakehouse.md)
- [ADR 0003 — Gold Star Schema v2](adr/0003-gold-star-schema-v2.md)
- [ADR 0004 — Step Functions Over Lambda](adr/0004-step-functions-over-lambda.md)

## Related Documentation

- [Data Dictionary](../data-dictionary.md)
- [BI & Power BI Guide](../bi/powerbi-athena-guide.md)
- [ML Problem Definition & Serving](../ml/problem-and-serving.md)
- [ML Benchmark Report (Phase 6)](../ml/benchmark-phase6.md)
- [ML Extensions Report (Phase 7)](../ml/extensions-phase7.md)
- [Contracts Overview](../../contracts/README.md)
