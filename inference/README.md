# NYC Taxi Fare Inference (`taxi-inference`)

End-to-end FastAPI + React/Leaflet inference application for NYC yellow taxi fare prediction, packaged as a member of the root `uv` workspace.

See [docs/ml/problem-and-serving.md](../docs/ml/problem-and-serving.md) for the ML problem statement, request flow, and Phase 6 roadmap, and [contracts/api/openapi.v1.json](../contracts/api/openapi.v1.json) for the CI-enforced OpenAPI schema.

## Structure

- `backend/`: FastAPI inference API (`GET /api/v1/health`, `POST /api/v1/predict`)
- `frontend/`: React + TypeScript + Leaflet UI
- `models/`: local persisted model artifacts (`.pkl` git-ignored; Phase 6 moves to S3 model registry)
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
docker run --rm -p 8000:8000 nyc-taxi-inference
```

Open `http://localhost:8000` in the browser. The built React UI is served from the same container and the API is available under `http://localhost:8000/api/v1`.

## Notes

- The frontend only sends raw coordinates, `vendor_name`, and `rate_code_name`.
- The backend performs OSRM routing, feature engineering, and scikit-learn pipeline inference.
- `PredictionService` loads `models/gradient_boosting_model_v3.pkl` first and falls back to `models/random_forest_model_v3.pkl`.
- After changing any FastAPI route or Pydantic schema, regenerate the OpenAPI contract with `uv run python scripts/export_openapi.py`.
