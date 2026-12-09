# NYC Yellow Taxi Data Pipeline & Fare Prediction

A Big Data course project implementing an event-driven, serverless **Medallion data pipeline on AWS** using **Amazon S3**, **AWS Lambda**, and **PySpark on AWS Glue** to transform multi-million-row NYC Yellow Taxi trip files into a partitioned Star Schema data lake, paired with local PySpark/scikit-learn regression modeling and a containerized FastAPI + React fare estimation service.

![Python](https://img.shields.io/badge/Python-3.10-blue.svg)
![AWS](https://img.shields.io/badge/AWS-S3%20%7C%20Lambda%20%7C%20Glue-orange.svg)
![PySpark](https://img.shields.io/badge/Apache%20Spark-PySpark-E25A1C.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-%3E%3D0.115.0-009688.svg)
![scikit-learn](https://img.shields.io/badge/scikit--learn-%3E%3D1.5.0-F7931E.svg)
![React](https://img.shields.io/badge/React-18.3-61DAFB.svg)
![Docker](https://img.shields.io/badge/Docker-Multi--stage-2496ED.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## Problem Statement & Value

Processing multi-million-row NYC TLC Yellow Taxi trip datasets (`11,382,048` rows in a single-month Feb 2016 Silver sample; `47,248,456` rows in the multi-month Gold `fact_trips` table) on a single machine creates memory bottlenecks and brittle manual workflows.

- **Serverless Cloud ETL (AWS Glue + PySpark)**: Distributed schema standardization, deduplication, and Star Schema modeling run on demand via AWS Glue PySpark jobs triggered by S3 uploads through AWS Lambda—eliminating idle cluster overhead.
- **Medallion Lakehouse Layout**: Separates raw ingestion (`Bronze`), typed Parquet (`Silver`), and analytics-ready Star Schema tables (`Gold`: `fact_trips` + 4 dimensions partitioned by `year`/`month`).
- **Downstream ML & Fare Estimation**: Reuses the Gold Star Schema for offline regression training (`fare_amount`) and serves predictions alongside OSRM road routes through a Dockerized FastAPI + React interface.

---

## Architecture & Pipeline

### AWS Cloud Medallion Pipeline Overview

![AWS Serverless Data Pipeline Architecture](assets/aws_data_pipeline_architecture.png)

*Core end-to-end AWS serverless data pipeline: S3 Medallion storage (Bronze → Silver → Gold), AWS Lambda S3 triggers, AWS Glue PySpark ETL jobs, and downstream Glue Data Catalog, Athena, Power BI, and ML consumption.*

### Implemented Code Flow

The diagram below reflects the **actual implemented flow in this repository**, including the manual hand-offs between the AWS ETL pipeline, local ML training notebooks, and the inference service.

```mermaid
flowchart LR
    subgraph AWS["AWS Serverless Medallion Pipeline (src/)"]
        direction LR
        S3B["S3 Bronze (CSV / Parquet)"] --> L1["Lambda: bronze_to_silver_trigger.py"]
        L1 --> G1["AWS Glue PySpark: etl_bronze_to_silver.py"]
        G1 --> S3S["S3 Silver (Parquet)"]
        S3S --> L2["Lambda: silver_to_gold_trigger.py"]
        L2 --> G2["AWS Glue PySpark: etl_silver_to_gold.py"]
        G2 --> S3G["S3 Gold Star Schema (fact_trips + 4 dims)"]
    end

    subgraph LOCAL_ML["Local ML Training (notebooks/ - Disconnected)"]
        direction LR
        LG["Local Gold Parquet (data/gold/parquet/)"] --> SP["Local PySpark Join, Cleaning & 5% Sample"]
        SP --> SK["Scikit-learn Pipelines (LR / RF / GBR)"]
        SK --> PKL["Local Models (models/*_v3.pkl)"]
    end

    subgraph INFER["Real-Time Inference Service (inference/ - Disconnected)"]
        direction LR
        UI["React + Leaflet UI (App.tsx)"] --> API["FastAPI Backend (/api/v1/predict)"]
        API --> OSRM["OSRM Public Routing API"]
        OSRM --> FE["Feature Engineering Service"]
        FE --> PRED["Prediction Service (joblib)"]
        PRED --> API
    end

    S3G -. "Manual export / local copy" .-> LG
    PKL -. "Manual copy to inference/models/" .-> PRED
```

- **Local ETL Drafts**: `notebooks/bronze-to-silver.ipynb` and `notebooks/silver-to-gold.ipynb` are local PySpark prototyping notebooks reading `data/bronze/` -> `data/silver/` -> `data/gold/`.
- **External AWS Services (Outside Repo)**: The cloud architecture diagrams (`assets/aws_data_pipeline_architecture.png` and `assets/aws_deployment_architecture.png`) also illustrate AWS Glue Data Catalog, AWS Athena, Power BI, IAM, CloudWatch, and EC2 behind an AWS Load Balancer. No IaC (Terraform/SAM/CDK), Athena SQL, or Power BI files are committed in this repository.

### Cloud Deployment Architecture

![AWS Cloud Deployment Architecture](assets/aws_deployment_architecture.png)

*Containerized inference deployment on AWS (`us-east-1` VPC): Docker image pushed to Docker Hub, pulled onto EC2 instances, and served to clients behind an AWS Load Balancer (provisioned outside this repository).*

---

## Pipeline Stages & Module Mapping

| Stage | File | Main Functions / Classes |
|---|---|---|
| **Extract / Trigger (Bronze → Silver)** | `src/lambda/bronze_to_silver_trigger.py` | `lambda_handler`, `build_silver_output_path` |
| **Transform / Cleaning (Bronze → Silver)** | `src/glue/etl_bronze_to_silver.py` | `get_job_args`, `create_spark_session`, `read_input_data`, `clean_data`, `write_output_data`, `main` |
| **Extract / Trigger (Silver → Gold)** | `src/lambda/silver_to_gold_trigger.py` | `lambda_handler` |
| **Dimensional Modeling & Load (Silver → Gold)** | `src/glue/etl_silver_to_gold.py` | `create_dim_date`, `create_dim_vendor`, `create_dim_payment`, `create_dim_rate_code`, `create_fact_trips`, `update_dimension`, `update_fact`, `path_exists`, `read_existing_parquet`, `main` |
| **Local ETL Prototyping** | `notebooks/bronze-to-silver.ipynb`, `notebooks/silver-to-gold.ipynb` | Local PySpark exploration on `yellow_tripdata_2016-02.csv` |
| **Feature Engineering & ML Training** | `notebooks/machine-learning.ipynb` | Star schema join, domain filters, `remove_outliers_iqr_spark`, `build_pipeline`, `train_models`, `evaluate_models` |
| **Inference & Visualization** | `inference/backend/app.py`, `inference/backend/api/routes.py`, `inference/backend/services/{routing,feature_engineering,prediction}_service.py`, `inference/frontend/src/App.tsx` | `predict`, `healthcheck`, `RoutingService.get_route`, `FeatureEngineeringService.build_features`, `PredictionService.predict`, Leaflet map UI |

---

## Data Sources & Schema

### Input Dataset
- **Source**: NYC TLC Yellow Taxi Trip Records ([Official Data Dictionary](http://nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf)).
- **Format**: Batch `.csv` (with header) or `.parquet` uploaded under `s3://<BUCKET>/bronze/year=YYYY/month=MM/<file>`.
- **Verified Scale** (from notebook outputs):
  - Single-month Silver sample (`yellow_tripdata_2016-02.csv`): `11,382,048` rows.
  - Multi-month Gold `fact_trips` dataset: `47,248,456` rows.
  - Sampled ML dataset (5% post-cleaning): `1,886,177` rows.
- **TODO:** Confirm the exact date range (months/years) and total raw storage size ingested into S3 Bronze.

### Bronze → Silver Standardized Schema (19 Columns)

| Silver Column | Spark Type | Bronze Source Column |
|---|---|---|
| `vendor_id` | `integer` | `VendorID` |
| `pickup_datetime`, `dropoff_datetime` | `timestamp` | `tpep_pickup_datetime`, `tpep_dropoff_datetime` |
| `passenger_count`, `rate_code_id`, `payment_type` | `integer` | `passenger_count`, `RateCodeID`, `payment_type` |
| `store_and_fwd_flag` | `string` | `store_and_fwd_flag` |
| `trip_distance_miles` | `double` | `trip_distance` |
| `pickup_longitude`, `pickup_latitude`, `dropoff_longitude`, `dropoff_latitude` | `double` | Same names |
| `fare_amount`, `extra_amount`, `mta_tax_amount`, `tip_amount`, `tolls_amount`, `improvement_surcharge`, `total_amount` | `double` | `fare_amount`, `extra`, `mta_tax`, `tip_amount`, `tolls_amount`, `improvement_surcharge`, `total_amount` |

### Gold Star Schema (Parquet on S3)

![Gold Layer Star Schema](assets/gold_star_schema.png)

| Table | S3 Prefix | Key / Partition | Columns |
|---|---|---|---|
| `fact_trips` | `gold/fact_trips/` | PK: `trip_id` (SHA-256 of vendor, pickup/dropoff timestamps, fare, distance); Partitioned by `year`, `month` | 27 columns: `trip_id`, `date_key`, `vendor_id`, `payment_type`, `rate_code_id`, `passenger_count`, `trip_distance_miles`, 7 fare/charge columns, `pickup_datetime`, `dropoff_datetime`, `pickup_hour`, `duration_minutes`, `fare_per_mile`, `tip_percentage`, `is_rush_hour`, 4 coordinate columns, `year`, `month` |
| `dim_date` | `gold/dim_date/` | PK: `date_key` (`YYYYMMDD` int) | `full_date`, `date_key`, `year`, `month`, `day`, `weekday` (Spark `dayofweek` 1–7), `quarter`, `is_weekend` |
| `dim_vendor` | `gold/dim_vendor/` | PK: `vendor_id` | `vendor_id`, `vendor_name` (`Creative Mobile Technologies`, `VeriFone Inc`, `Unknown`) |
| `dim_payment` | `gold/dim_payment/` | PK: `payment_type` | `payment_type`, `payment_name` (`Credit Card`, `Cash`, `No Charge`, `Dispute`, `Unknown`, `Voided Trip`, `Other`) |
| `dim_rate_code` | `gold/dim_rate_code/` | PK: `rate_code_id` | `rate_code_id`, `rate_code_name` (`Standard Rate`, `JFK`, `Newark`, `Nassau or Westchester`, `Negotiated Fare`, `Group Ride`, `Other`) |

### Inference API Schema (`POST /api/v1/predict`)
- **Request (`PredictRequest`)**: `pickup_latitude` (`[-90, 90]`), `pickup_longitude` (`[-180, 180]`), `dropoff_latitude` (`[-90, 90]`), `dropoff_longitude` (`[-180, 180]`), `vendor_name` (`str`), `rate_code_name` (`str`).
- **Response (`PredictResponse`)**: `predicted_fare` (`float`), `trip_distance_miles` (`float`), `currency` (`"USD"`), `route_geometry` (`list[list[float]]`).

---

## Modeling & ML Methodology

Implemented in `notebooks/machine-learning.ipynb` (regression predicting `fare_amount`):

1. **Star Schema Join & Domain Filtering (Local PySpark)**:
   - Left-joins `fact_trips` with all 4 dimensions, drops nulls/duplicates, and filters: `passenger_count` in `[1, 6]`, `duration_minutes` in `(0.5, 180)`, `trip_distance_miles` in `(0.1, 100)`, `fare_amount` in `(2.5, 500)`, NYC coordinates `lat [40.5, 41.0]` and `lon [-74.5, -72.5]`, `est_speed < 1.33` mi/min.
   - Applies Spark IQR outlier removal (`approxQuantile` with `relativeError=0.01`, `contamination=1.5`) across numeric columns.
2. **Feature Engineering**:
   - Computes `manhattan_dist` (degree-based L1 distance), `haversine_dist` (miles, Earth radius `3956.0`), `est_speed`, `pickup_hour_sin`, and `pickup_hour_cos`.
   - Cell 18 selects 10 model features (`trip_distance_miles`, `pickup_latitude`, `pickup_longitude`, `dropoff_latitude`, `dropoff_longitude`, `manhattan_dist`, `haversine_dist`, `rate_code_name`, `vendor_name`, `weekday`) and samples `5%` (`seed=42`, `1,886,177` rows) into Pandas.
3. **Training & Preprocessing**:
   - Split: `train_test_split(test_size=0.2, random_state=42, shuffle=True)`.
   - `ColumnTransformer`: `StandardScaler` (for Linear Regression) or `"passthrough"` (for tree models) on numeric features + `OneHotEncoder(handle_unknown="ignore")` on categorical features.
   - Models evaluated:
     - `LinearRegression()`
     - `RandomForestRegressor(n_estimators=100, max_depth=10, min_samples_leaf=2, random_state=42, n_jobs=-1)`
     - `GradientBoostingRegressor(n_estimators=100, random_state=42)` — selected primary model.
   - Artifacts exported via `joblib.dump(..., compress=3)` to `../models/gradient_boosting_model_v3.pkl` and `../models/random_forest_model_v3.pkl`.

---

## Tech Stack

| Layer | Technology | Verified Version | Source |
|---|---|---|---|
| **Cloud Storage** | Amazon S3 | Managed AWS service | `src/glue/`, `src/lambda/` |
| **Distributed ETL** | AWS Glue, PySpark | `pyspark>=3.4.0` in `requirements.txt` (Glue 4.0 / 5.0 compatible via `AnalysisException` fallback); **TODO:** Confirm exact AWS Glue version used in AWS Console | `src/glue/*.py`, `requirements.txt` |
| **Event Orchestration** | AWS Lambda, `boto3`, `botocore` | Declared in `requirements.txt` (unpinned) | `src/lambda/*.py`, `src/glue/etl_silver_to_gold.py` |
| **Python Runtime** | Python | `3.10` (`3.10-slim` Docker, `3.10.12` notebooks) | `inference/Dockerfile:12`, `notebooks/*.ipynb` |
| **ML & Analytics** | `scikit-learn`, `pandas`, `numpy`, `joblib`, `matplotlib`, `seaborn` | `scikit-learn>=1.5.0`, `pandas>=2.2.0`, `numpy>=1.26.0`, `joblib>=1.4.0` (`matplotlib`, `seaborn` declared unpinned in `requirements.txt`) | `requirements.txt`, `inference/requirements.txt`, `notebooks/machine-learning.ipynb` |
| **Inference API** | `fastapi`, `uvicorn`, `httpx`, `pydantic-settings`, `python-dotenv` | `fastapi>=0.115.0`, `uvicorn[standard]>=0.30.0`, `httpx>=0.27.0`, `pydantic-settings>=2.4.0`, `python-dotenv>=1.0.1` | `inference/requirements.txt` |
| **Frontend UI** | React, TypeScript, Vite, Leaflet, React-Leaflet, Axios | `react ^18.3.1`, `typescript ^5.6.3`, `vite ^5.4.10`, `leaflet ^1.9.4`, `react-leaflet ^4.2.1`, `axios ^1.7.9` | `inference/frontend/package.json` |
| **Routing & Packaging** | OSRM Public API, Docker | `node:20-slim`, `python:3.10-slim` | `inference/Dockerfile`, `routing_service.py` |

> **Dependency Note**: Root `requirements.txt` declares ETL and notebook packages (`awsglue` is supplied by the AWS Glue runtime), while `inference/requirements.txt` declares inference API dependencies.

---

## Project Structure

```text
cloud-taxi-price-pipeline/
├── assets/
│   ├── aws_data_pipeline_architecture.png
│   ├── aws_deployment_architecture.png
│   ├── gold_star_schema.png
│   └── inference_web_ui.png
├── src/
│   ├── glue/
│   │   ├── etl_bronze_to_silver.py
│   │   └── etl_silver_to_gold.py
│   └── lambda/
│       ├── bronze_to_silver_trigger.py
│       └── silver_to_gold_trigger.py
├── notebooks/
│   ├── bronze-to-silver.ipynb
│   ├── silver-to-gold.ipynb
│   └── machine-learning.ipynb
├── inference/
│   ├── backend/
│   │   ├── api/routes.py
│   │   ├── schemas/predict.py
│   │   ├── services/
│   │   │   ├── feature_engineering_service.py
│   │   │   ├── prediction_service.py
│   │   │   └── routing_service.py
│   │   ├── utils/logging.py
│   │   ├── app.py
│   │   ├── config.py
│   │   └── main.py
│   ├── frontend/
│   │   ├── src/
│   │   │   ├── styles/global.css
│   │   │   ├── App.tsx
│   │   │   ├── main.tsx
│   │   │   └── vite-env.d.ts
│   │   ├── index.html
│   │   ├── package.json
│   │   ├── package-lock.json
│   │   ├── tsconfig.json
│   │   └── vite.config.ts
│   ├── docs/
│   │   ├── implementation.md
│   │   ├── problem_definition_v1.md
│   │   └── problem_definition_v2.md
│   ├── models/
│   │   └── .gitkeep
│   ├── .dockerignore
│   ├── .env.example
│   ├── Dockerfile
│   ├── README.md
│   └── requirements.txt
├── .env.example
├── .gitignore
├── LICENSE
├── README.md
└── requirements.txt
```

---

## How to Run

### Prerequisites
- **AWS Cloud ETL**: AWS account with S3 bucket, AWS Glue (PySpark >= 3.4 runtime), AWS Lambda, and IAM roles granting S3 read/write and `glue:StartJobRun`.
- **Local Notebooks**: Python 3.10, JDK (for local PySpark), Jupyter, and PySpark/ML packages (`pyspark`, `pandas`, `numpy`, `scikit-learn`, `joblib`, `matplotlib`, `seaborn`).
- **Inference Service**: Docker (recommended) or Python 3.10 + Node.js 20, plus outbound internet access to OSRM (`https://router.project-osrm.org`).

### 1. Cloud Medallion ETL (AWS S3 + Lambda + Glue)
1. Deploy `src/glue/etl_bronze_to_silver.py` and `src/glue/etl_silver_to_gold.py` as two AWS Glue PySpark jobs.
2. Deploy `src/lambda/bronze_to_silver_trigger.py` (S3 `ObjectCreated` trigger on `bronze/`, env `GLUE_JOB_NAME=<BRONZE_TO_SILVER_JOB>`) and `src/lambda/silver_to_gold_trigger.py` (S3 `ObjectCreated` trigger on `silver/`, env `GLUE_JOB_NAME=<SILVER_TO_GOLD_JOB>`; automatically skips non-`.parquet` objects such as `_SUCCESS`).
3. Trigger the pipeline by uploading a monthly raw file following the partition convention, or start Glue jobs manually via AWS CLI:

```bash
# Event-driven trigger via S3 upload
aws s3 cp yellow_tripdata_2016-02.csv s3://<BUCKET>/bronze/year=2016/month=02/yellow_tripdata_2016-02.csv

# Manual AWS Glue Job 1 (Bronze -> Silver)
aws glue start-job-run \
  --job-name <BRONZE_TO_SILVER_JOB> \
  --arguments '{"--INPUT_PATH":"s3://<BUCKET>/bronze/year=2016/month=02/yellow_tripdata_2016-02.csv","--OUTPUT_PATH":"s3://<BUCKET>/silver/year=2016/month=02/"}'

# Manual AWS Glue Job 2 (Silver -> Gold)
aws glue start-job-run \
  --job-name <SILVER_TO_GOLD_JOB> \
  --arguments '{"--INPUT_PATH":"s3://<BUCKET>/silver/year=2016/month=02/"}'
```

- **Caveats**: Both Glue scripts import `awsglue.utils.getResolvedOptions` (cannot run standalone outside AWS Glue without mocking). `src/glue/etl_silver_to_gold.py` resolves the target Gold bucket from optional `--OUTPUT_BUCKET`, `OUTPUT_BUCKET` env var, or the `s3://` bucket in `--INPUT_PATH` (fallback `nyc-yellow-taxi-data-lake`).
- **TODO:** Document the AWS Glue worker type, DPU count, IAM role policies, and S3 event notification suffix filters used in AWS Console.

### 2. Local ETL Prototyping & ML Training (`notebooks/`)
- Place downloaded Gold Parquet tables under `data/gold/parquet/{fact_trips,dim_date,dim_vendor,dim_payment,dim_rate_code}/` and run `notebooks/machine-learning.ipynb` from the `notebooks/` directory.
- **Caveats**:
  - Trained `.pkl` files are written to `../models/` and must be manually copied to `inference/models/` before running the inference service.

### 3. Real-Time Inference Service (`inference/`)
Ensure `inference/models/gradient_boosting_model_v3.pkl` (or fallback `random_forest_model_v3.pkl`) exists first.

```bash
# Option A: Full-stack multi-stage Docker container (API + React UI on port 8000)
cd inference
docker build -t nyc-taxi-inference .
docker run --rm -p 8000:8000 nyc-taxi-inference

# Option B: Local development (two terminals)
cd inference && uvicorn backend.app:app --reload --port 8000
cd inference/frontend && npm run dev
```

- **Caveats**: `inference/models/.gitkeep` ensures `docker build` succeeds out-of-the-box, while trained `.pkl` model files are still required in `inference/models/` at runtime for `POST /api/v1/predict`.

---

## Configuration

### Environment Variables

| Variable | Component | Default / Placeholder | Purpose |
|---|---|---|---|
| `GLUE_JOB_NAME` | `src/lambda/*.py` | `<GLUE_JOB_NAME>` (required) | Target AWS Glue job started by Lambda |
| `OUTPUT_BUCKET` | `src/glue/etl_silver_to_gold.py` | Derived from `INPUT_PATH` S3 bucket (fallback `nyc-yellow-taxi-data-lake`) | Optional S3 bucket override for Gold outputs (also accepts `--OUTPUT_BUCKET` CLI arg) |
| `BACKEND_HOST` / `BACKEND_PORT` | `inference/backend/config.py` | `0.0.0.0` / `8000` | Uvicorn bind host and port |
| `API_V1_PREFIX` | `inference/backend/config.py` | `/api/v1` | FastAPI route prefix |
| `LOG_LEVEL` | `inference/backend/config.py` | `INFO` | Python logging verbosity |
| `CORS_ORIGINS` | `inference/backend/config.py` | `["http://localhost:3000", "http://localhost:5173"]` | Allowed frontend origins |
| `MODEL_PATH` | `inference/backend/config.py` | `models/gradient_boosting_model_v3.pkl` | Primary serialized scikit-learn pipeline |
| `FALLBACK_MODEL_PATH` | `inference/backend/config.py` | `models/random_forest_model_v3.pkl` | Secondary fallback model |
| `OSRM_BASE_URL` / `OSRM_PROFILE` | `inference/backend/config.py` | `https://router.project-osrm.org` / `driving` | Routing API endpoint and profile |
| `VITE_BACKEND_BASE_URL` | `inference/frontend/src/App.tsx` | `http://localhost:8000/api/v1` (`/api/v1` in Docker) | Frontend API base URL |

### Key Hardcoded Constants & Parameters
- **Default Gold S3 bucket fallback**: `DEFAULT_OUTPUT_BUCKET = "nyc-yellow-taxi-data-lake"` (`src/glue/etl_silver_to_gold.py:16`, used only when `--OUTPUT_BUCKET`, `OUTPUT_BUCKET`, and `s3://` `INPUT_PATH` are absent).
- **S3 prefixes**: `bronze/`, `silver/`, `gold/{dim_date,dim_vendor,dim_payment,dim_rate_code,fact_trips}/`.
- **Rush hour windows**: `pickup_hour` in `7–9` or `16–19` (`src/glue/etl_silver_to_gold.py:258`).
- **Local Spark ML settings**: `local[*]`, `spark.driver.memory=4g`, `spark.driver.maxResultSize=2g`, `spark.sql.execution.arrow.pyspark.enabled=true`, `spark.sql.files.maxPartitionBytes=33554432` (32 MB) (`notebooks/machine-learning.ipynb:55-62`).
- **ML reproducibility**: `seed=42`, `random_state=42`, `fraction=0.05`, `test_size=0.2`.
- **Inference constants**: OSRM HTTP timeout `10.0s` (`routing_service.py:45`), `MILES_PER_METER = 0.000621371` (`feature_engineering_service.py:11`).

---

## Engineering Reliability

### Implemented in Code
- **Input & Path Validation**: Rejects unsupported Bronze file extensions (`ValueError` in `etl_bronze_to_silver.py:39`), invalid `s3://` URIs (`etl_silver_to_gold.py:41`), and non-`bronze/` keys (`bronze_to_silver_trigger.py:25`); skips non-`.parquet` or out-of-prefix Silver events (`silver_to_gold_trigger.py:25-33`).
- **Safe S3 Existence Checks & Glue Compatibility**: `path_exists()` and `read_existing_parquet()` in `etl_silver_to_gold.py` handle missing buckets/prefixes (`NoSuchBucket`/`404` `ClientError` and `AnalysisException` with PySpark 3.3 / 3.4+ import fallback).
- **Deduplication & Deterministic Keys**: Dimension tables deduplicate on business keys (`dropDuplicates(business_key_columns)`); `fact_trips` generates a deterministic SHA-256 `trip_id`.
- **ML & Serving Safeguards**: Fixed random seeds (`42`), `OneHotEncoder(handle_unknown="ignore")`, primary/fallback model loading in `PredictionService`, Pydantic coordinate range validation (`PredictRequest`), frontend NYC bounding-box check, `10.0s` OSRM timeout, Python `logging`, and `GET /api/v1/health`.

### Not Yet Implemented
- No retry/backoff, Dead-Letter Queue (DLQ), or concurrency throttling for Lambda/Glue/OSRM.
- No idempotent upsert/overwrite on `fact_trips` (re-running a Silver file appends duplicate rows).
- No automated unit/integration tests, CI/CD workflow, IaC templates, or Glue/Lambda structured logging/alerting code.

---

## Results & Benchmarks

### ML Model Evaluation (Verified from `notebooks/machine-learning.ipynb:1143-1147`)
Evaluated on the 20% test split of `1,886,177` sampled records (from `47,248,456` Gold `fact_trips` rows):

| Model | MSE | RMSE (USD) | MAE (USD) | R² |
|---|---:|---:|---:|---:|
| **Gradient Boosting** (`n_estimators=100`) | 2.426626 | 1.557763 | 1.102521 | 0.808409 |
| **Random Forest** (`n_estimators=100, max_depth=10, min_samples_leaf=2`) | 2.437806 | 1.561347 | 1.100569 | 0.807526 |
| **Linear Regression** (scaled numerics) | 2.678847 | 1.636718 | 1.167031 | 0.788495 |

### Operational & Pipeline Benchmarks
- **Verified Data Scale**: `11,382,048` Silver rows (`2016-02` sample, `notebooks/silver-to-gold.ipynb:153`) → `47,248,456` Gold `fact_trips` rows (`notebooks/machine-learning.ipynb:115`).
- **TODO:** Add measured AWS Glue job runtime, DPU configuration, and throughput per monthly file from AWS Glue job run history.
- **TODO:** Add Bronze-to-Silver valid record retention rate from actual Glue run logs.
- **TODO:** Add measured inference API latency (p50/p95) and AWS monthly cost breakdown.

### Deployed Inference Web Interface

![Deployed NYC Taxi Fare Prediction Web UI](assets/inference_web_ui.png)

*Deployed React + Leaflet web interface for interactive pickup/dropoff selection within NYC bounds, OSRM route visualization, and real-time fare prediction.*

---

## Limitations & Roadmap

- **Training-Serving Feature Skew**: `manhattan_dist` is computed in raw coordinate degrees during training (`notebooks/machine-learning.ipynb:334-336`) vs. miles (with double-applied cosine) in serving (`feature_engineering_service.py:60-66`), and `weekday` is an integer (`1–7`) in training vs. a weekday string (`"Monday"`) in serving (`feature_engineering_service.py:88`). Unifying feature logic in a shared module and retraining is top priority.
- **S3 Read/Overwrite & Idempotency**: `update_dimension()` lazily reads and overwrites the same S3 path (`etl_silver_to_gold.py:101-110`), and `update_fact()` blindly appends (`etl_silver_to_gold.py:122-130`). Migrating Gold tables to **Apache Iceberg** or **Delta Lake** (with `MERGE INTO`) or staging-path atomic swaps will make jobs safe and idempotent.
- **Bronze → Silver Scalability & Data Quality**: Replace `coalesce(1)` (`etl_bronze_to_silver.py:153`), move `dropna()` after type casting, and add domain validation/quarantine rules in Glue rather than deferring filtering to the ML notebook.
- **Lambda Orchestration**: Iterate over all `event["Records"]` in both Lambdas and add SQS/DLQ or Step Functions orchestration to handle Glue concurrency limits and retries.
- **Inference Performance**: Load the `joblib` model once at FastAPI startup (`lifespan`) instead of per `POST /predict` call (`routes.py:31`), reuse `httpx.AsyncClient`, and self-host OSRM or add fallback routing.
- **Engineering Hygiene**: Add IaC (Terraform/SAM), `pytest` unit tests, CI checks, and S3-backed model versioning to connect training and inference.

---

## Author

**An Le**  
[![GitHub](https://img.shields.io/badge/GitHub-@Le--AnV-181717?style=flat-square&logo=github)](https://github.com/Le-AnV)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-An%20Le-0A66C2?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/an-le-van-87b267371/)
