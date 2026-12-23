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
| **ML & Inference** | `scikit-learn` / LightGBM + MLflow + FastAPI + React | Shared feature logic, time-based split, versioned S3 model artifacts, and real-time fare prediction with OSRM routing. | [fare_features_v2.yaml](../../contracts/ml/fare_features_v2.yaml) |

## Current vs. Target Transition

The repository is evolving incrementally across phases:

- **Completed in code (Phases 1–4):** Terraform foundation, `src/taxi_etl/` Bronze-to-Silver & Silver-to-Gold Star Schema v2 on Apache Iceberg, EventBridge S3 trigger, Step Functions `taxi-etl` & `taxi-etl-backfill` (Distributed Map), CloudWatch/Glue failure alarms, SNS email alerts, least-privilege IAM roles, and CI validation (`terraform.yml`, `validate_asl.py`, `tests/contracts/`). Legacy `src/triggers_legacy/` (former `src/lambda/`) and `src/glue/` scripts have been retired in Phase 4 Task 4.
- **Upcoming:** Athena workgroup, SQL views & Iceberg marts + Power BI guide (**Phase 5**), followed by ML feature parity, time-based training, MLflow & S3 model registry (**Phase 6**).
- **Inference service (`inference/`):** Already runs FastAPI + React + OSRM with locked `uv` dependencies and unit tests. Train/serve feature skew and startup model loading are tracked for Phase 6 (see [problem-and-serving.md](../ml/problem-and-serving.md)).

## Security & Free-Tier Cost Guardrails

- **Storage & IAM:** Single Terraform-managed S3 data-lake bucket with SSE-S3 (`AES256` + bucket key), Block Public Access enabled, TLS-only bucket policy, and prefix-scoped Glue IAM roles. No KMS CMK or storage-class transitions for the 4-file dataset.
- **Compute & Query Limits:** Glue jobs capped at `G.1X` with `2` workers, short timeouts, and `MaxConcurrentRuns=1`; Athena workgroup enforces per-query byte-scan limits; no Redshift or QuickSight.
- **Budget:** AWS Budgets alarm at **$10/month** (50% actual, 80% actual, 100% forecasted) in `us-east-1`; Phase 1 foundation targets **< $1/month**.

## Architecture Decision Records

- [ADR 0001 — uv Workspace and Python 3.11](adr/0001-uv-workspace-and-python311.md)
- [ADR 0002 — Single-Bucket Iceberg Lakehouse](adr/0002-single-bucket-iceberg-lakehouse.md)
- [ADR 0003 — Gold Star Schema v2](adr/0003-gold-star-schema-v2.md)
- [ADR 0004 — Step Functions Over Lambda](adr/0004-step-functions-over-lambda.md)

## Related Documentation

- [Data Dictionary](../data-dictionary.md)
- [ML Problem Definition & Serving](../ml/problem-and-serving.md)
- [Contracts Overview](../../contracts/README.md)
