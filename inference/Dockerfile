FROM node:20-slim AS frontend-builder

WORKDIR /frontend

COPY inference/frontend/package.json inference/frontend/package-lock.json ./
RUN npm ci

COPY inference/frontend ./
ENV VITE_BACKEND_BASE_URL=/api/v1
RUN npm run build

FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY inference/pyproject.toml ./inference/pyproject.toml
COPY src/taxi_features/pyproject.toml ./src/taxi_features/pyproject.toml
RUN uv sync --locked --no-dev --no-install-workspace --package taxi-inference

COPY src/taxi_features ./src/taxi_features
RUN uv sync --locked --no-dev --no-editable --no-install-project --package taxi-inference

COPY inference/backend ./backend
COPY inference/models ./models
COPY --from=frontend-builder /frontend/dist ./backend/frontend_dist
COPY inference/README.md ./README.md

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
