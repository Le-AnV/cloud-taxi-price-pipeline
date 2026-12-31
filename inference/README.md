# NYC Taxi Fare Inference (`taxi-inference`)

End-to-end FastAPI + React/Leaflet inference application for NYC yellow taxi fare prediction, packaged as a member of the root `uv` workspace.

See [docs/ml/problem-and-serving.md](../docs/ml/problem-and-serving.md) for the ML problem statement and serving flow, [docs/ml/benchmark-phase6.md](../docs/ml/benchmark-phase6.md) for AWS Glue benchmark results, and [contracts/api/openapi.v1.json](../contracts/api/openapi.v1.json) for the CI-enforced OpenAPI schema.

## Structure

- `backend/`: FastAPI inference API (`GET /api/v1/health`, `POST /api/v1/predict`)
- `frontend/`: React + TypeScript + Leaflet UI
- `models/`: local offline fallback artifacts (`.pkl`/`.joblib` git-ignored; primary source at startup is the S3 Model Registry via `MODEL_REGISTRY_S3_URI` + `MODEL_VERSION`)
- `tests/`: fast offline unit tests (`pytest` + `respx`)
- `pyproject.toml`: `taxi-inference` workspace member definition
- `Dockerfile`: multi-stage container build (repo-root context)

## Run Locally

From the **repository root** (`cloud-taxi-price-pipeline/`):

```bash
# Install workspace dependencies (Python 3.11)
uv sync

# Start the FastAPI backend
uv run --package taxi-inference uvicorn backend.app:app --reload --app-dir inference

# Run backend unit tests
uv run pytest inference/tests
```

In a second terminal, start the React frontend:

```bash
cd inference/frontend
npm ci
npm run typecheck
npm run dev
```

The frontend connects to `http://localhost:8000/api/v1` by default (configurable via `VITE_BACKEND_BASE_URL`).

## Docker

Build from the **repository root** (required so `pyproject.toml` and `uv.lock` are in the build context):

```bash
docker build -f inference/Dockerfile -t nyc-taxi-inference .
docker run --rm -p 8000:8000 \
  -e MODEL_REGISTRY_S3_URI=s3://<bucket>/models/fare \
  -e MODEL_VERSION=v1 \
  -e ETA_MODEL_REGISTRY_S3_URI=s3://<bucket>/models/eta \
  -e ETA_MODEL_VERSION=v1 \
  -e ENABLE_FARE_QUANTILES=true \
  -e AWS_REGION=us-east-1 \
  nyc-taxi-inference
```

Open `http://localhost:8000` in the browser. The built React 19 UI is served from the same container and the API is available under `http://localhost:8000/api/v1`.

## Notes

- The frontend (**NYC Medallion Floating UI**) uses keyless OpenStreetMap tiles locked to North America / NYC Tri-State bounds, smooth fractional zoom controls, collapsible estimator panel, 4 preset NYC routes, departure time presets (`pickup_datetime`), pickup/dropoff swap & reset, and an 80% CQR fare interval bar.
- The backend performs OSRM routing, 31-feature engineering via shared `taxi_features` (`fare_features_v3.yaml`), and cached startup model inference.
- At startup (`lifespan`), FastAPI loads Fare (`models/fare/v1/model.joblib`), optional 80% CQR quantiles (`models/fare/v1/quantiles.joblib`), and optional ETA (`models/eta/v1/model.joblib`, separate cache dir) once from S3 with local offline fallback, exposing `model_version`, `model_source`, `eta_model_version`, `eta_model_source`, and `fare_quantiles_loaded` on `GET /api/v1/health`.
- After changing any FastAPI route or Pydantic schema, regenerate the OpenAPI contract with `PYTHONPATH=src:inference uv run python scripts/export_openapi.py`.
