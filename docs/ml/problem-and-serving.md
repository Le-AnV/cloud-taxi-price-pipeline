# ML Problem Definition & Online Serving

Consolidated English specification for the NYC Yellow Taxi fare prediction model and inference service (replacing the legacy drafts previously under `inference/docs/`).

## 1. Problem Statement & Scope

- **Task:** Supervised regression predicting `fare_amount` (USD) with 80% CQR uncertainty intervals (`fare_low`, `fare_high`) and trip ETA (`predicted_duration_minutes`) before a trip begins.
- **Value:** Give riders an immediate fare estimate, calibrated confidence interval, ETA, and OSRM route preview from pickup/dropoff coordinates, vendor, rate code, and optional departure time.
- **In scope:** Offline multi-task model training from Gold trip records, shared 31-feature engineering, FastAPI inference API, and interactive React 19 + Leaflet map UI.
- **Out of scope:** Ride booking, driver matching/tracking, payment processing, and live traffic-feed routing.

---

## 2. Diagnostic Notebooks & Historical Baseline

- **Active v2 showcase notebooks (executed against live S3 reports):**
  - `notebooks/01_lakehouse_eda_and_dq_v2.ipynb` — Bronze→Silver DQ funnel, feature distributions, hourly demand profile, and Monthly PSI Drift heatmap.
  - `notebooks/02_ml_benchmark_and_diagnostics_v2.ipynb` — Ablations, Fare/ETA/Demand benchmarks, segment errors, OSRM sensitivity, 80% CQR bands, and fare anomalies.
- **Historical v1 baseline (archived; replaced by Glue 5.0 + v2 notebooks):** trained on a 5% sample (`1,886,177` rows) of the legacy Gold dataset using an 80/20 random split (`random_state=42`) and a `scikit-learn` `ColumnTransformer` (`StandardScaler` for linear models / `"passthrough"` for trees + `OneHotEncoder(handle_unknown="ignore")`).

| Model | MSE | RMSE (USD) | MAE (USD) | R² |
|---|---:|---:|---:|---:|
| **Gradient Boosting** (`n_estimators=100`, primary) | 2.426626 | 1.557763 | 1.102521 | 0.808409 |
| **Random Forest** (`n_estimators=100, max_depth=10, min_samples_leaf=2`, fallback) | 2.437806 | 1.561347 | 1.100569 | 0.807526 |
| **Linear Regression** | 2.678847 | 1.636718 | 1.167031 | 0.788495 |

> **Current Production Models (Phases 6–7):**
> - **Fare (Phase 6):** AWS Glue 5.0 champion `lgbm_log1p_l2` trained on 31 shared features (`fare_features_v3.yaml`) with strict temporal splitting achieves **`test_clean` RMSE `$1.8841` / MAE `$1.0012` / R² `0.9677`**, `Standard Rate` RMSE **`$1.5139` / R² `0.9643`**, and **CQR `79.33%` interval coverage** (`$2.60` median width, `0.00%` crossing rate), served from `models/fare/v1/` (`model.joblib` + `quantiles.joblib`). See [benchmark-phase6.md](benchmark-phase6.md).
> - **ETA (Phase 7):** AWS Glue 5.0 champion `xgb_eta_hist_log1p` achieves **`test_clean` RMSE `4.0486 min` / R² `0.8512`** and **CQR `79.22%` interval coverage**, served from `models/eta/v1/`. See [extensions-phase7.md](extensions-phase7.md).

---

## 3. Online Inference Architecture (`inference/`)

```mermaid
flowchart LR
    UI["React + Leaflet UI<br/>(NYC map & inputs)"] -->|POST /api/v1/predict| API["FastAPI Backend"]
    API --> VAL["Pydantic Validation<br/>(PredictRequest)"]
    VAL --> OSRM["OSRM Routing API<br/>(distance & GeoJSON route)"]
    OSRM --> FE["FeatureEngineeringService<br/>(31 ordered features via taxi_features)"]
    FE --> PRED["PredictionService<br/>(S3 Model Registry v1 / local fallback)"]
    PRED -->|PredictResponse JSON| UI
```

### Responsibilities
- **Frontend (`inference/frontend/`):** Renders a desaturated OpenStreetMap/Leaflet map locked strictly to North America / NYC Tri-State bounds, smooth fractional zoom dock, collapsible **NYC Medallion Floating** estimator panel, 4 popular NYC route presets, swap/reset, departure time presets (`pickup_datetime`), and live `/api/v1/health` status badge. Performs zero feature engineering.
- **Backend (`inference/backend/`):**
  - `GET /api/v1/health`: liveness check returning `model_version`, `model_source`, `eta_model_version`, `eta_model_source`, and `fare_quantiles_loaded`.
  - `POST /api/v1/predict`: validates `PredictRequest` (optional `pickup_datetime`), calls `RoutingService` (OSRM, 10s timeout), builds the 31 ordered model features via `taxi_features`, scores cached startup artifacts (`models/fare/v1/model.joblib`, `models/fare/v1/quantiles.joblib`, `models/eta/v1/model.joblib` with separate cache directories and graceful fallback), and returns `PredictResponse` (`predicted_fare`, `fare_low`, `fare_high`, `confidence_level`, `predicted_duration_minutes`, `trip_distance_miles`, `currency: "USD"`, `route_geometry`).

### Authoritative Contracts
- **Active v3 feature contract (Phases 6–7):** [contracts/ml/fare_features_v3.yaml](../../contracts/ml/fare_features_v3.yaml) (31 features shared via `src/taxi_features`)
- **Legacy v2 feature contract (historical):** [contracts/ml/fare_features_v2.yaml](../../contracts/ml/fare_features_v2.yaml)
- **Model manifest schema:** [contracts/ml/model_manifest.schema.json](../../contracts/ml/model_manifest.schema.json)
- **FastAPI OpenAPI v1 snapshot (CI-enforced):** [contracts/api/openapi.v1.json](../../contracts/api/openapi.v1.json)
- **Phase 6 AWS Glue benchmark results:** [docs/ml/benchmark-phase6.md](benchmark-phase6.md)
- **Phase 7 ML extensions (ETA, Demand, Anomaly, PSI):** [docs/ml/extensions-phase7.md](extensions-phase7.md)

---

## 4. Phase 6 Remediation Status (All Resolved)

1. **Train/serve feature skew (`manhattan_dist` & `weekday`) — resolved in Task 1 (#29):**
   - Legacy notebook training computed `manhattan_dist` in raw coordinate degrees and `weekday` as Spark `dayofweek` integers (`1–7`).
   - Legacy serving applied an extra `cos(mid_lat)` factor on `53.0` and used naive server-local `datetime.now()` for `weekday`.
   - **Resolution:** Shared zero-dependency `src/taxi_features` workspace package conforming to `fare_features_v3.yaml` (`America/New_York` timezone, single-cos `manhattan_dist`, plus temporal & spatial NYC features) with scalar/Pandas/Spark parity tests.
2. **Per-request model loading — resolved in Task 5 (#33):** FastAPI now loads the model once at startup via `lifespan` from the S3 model registry (`MODEL_REGISTRY_S3_URI` + `MODEL_VERSION`, with local fallback) and exposes `model_version` + `model_source` on `GET /api/v1/health`.
   - Live registry artifact: `s3://taxi-dev-lake-472125991652/models/fare/v1/model.joblib` + schema-validated `manifest.json` (`mlflow_run_id: 86dee8c7035846e29a92789c00679247`, `iceberg_snapshot_id: 3648004426419066954`).
3. **Random split vs. time-based split — resolved in Tasks 2–4 (#30–#32):** Switched to a strict temporal split (`train`: `2015-01`, `2016-01`, `2016-02-01..14`; `val`: `2016-02-15..29`; `test`: `2016-03-01..31`), tracked runs in serverless MLflow on S3, and recorded the Gold Iceberg `snapshot_id` in `manifest.json`.
4. **Distance source mismatch — resolved in Task 3 (#31):** Evaluated segment residuals across rate codes/distance/time buckets and OSRM `±5%`/`±10%` distance perturbation sensitivity in [benchmark-phase6.md](benchmark-phase6.md) (`±5%` shifts RMSE by ~`3–4%`).
