# Contributing Guide

## Prerequisites

- **Python tooling:** [`uv`](https://docs.astral.sh/uv/) `>= 0.13` (manages Python `3.11` and `.venv/` automatically)
- **Frontend:** Node.js `20+` and `npm`
- **Spark ETL tests (Phase 2+):** Java `17` (Temurin / OpenJDK 17, matching AWS Glue 5.0 / PySpark 3.5)
- **Containers:** Docker (for verifying `inference/Dockerfile`)
- **Infrastructure (Phase 1 Task 4+):** Terraform `>= 1.11` and AWS CLI with a non-root IAM profile

## Quickstart Commands

Run all commands from the repository root (`cloud-taxi-price-pipeline/`):

```bash
# Bootstrap .venv with dev + taxi-inference dependencies
uv sync

# Install optional ETL, ML, or Notebooks groups
uv sync --group etl
uv sync --group ml
uv sync --group ml --group notebooks

# Lint and format check
uv run ruff check .
uv run ruff format --check .

# Run all non-Spark unit + contract tests
uv run python -m pytest -m "not spark"

# Run contract tests only
uv run python -m pytest -m contract

# Run local PySpark + Iceberg ETL tests (requires Java 17)
uv run --group etl python -m pytest -m spark

# Install local git pre-commit hooks (one-time)
uv run pre-commit install

# Frontend typecheck and build
cd inference/frontend && npm ci && npm run typecheck && npm run build
```

## Branch, Commit & PR Conventions

- **Branch naming:** `<type>/<short-slug>` off an up-to-date `main` (for example: `feat/silver-iceberg`, `fix/osrm-slash`, `chore/ci`, `docs/structure-docs-contracts`).
- **Commit style:** [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `chore:`, `ci:`, `docs:`, `style:`, `test:`, `refactor:`). Keep mechanical formatting changes isolated in a dedicated `style:` commit when possible.
- **Pull Requests:**
  - Scope each PR to a single reviewable task and link the GitHub Issue with `Closes #<id>`.
  - Complete the checklist in [.github/pull_request_template.md](.github/pull_request_template.md).
  - All checks aggregated under **`CI Gate`** (`lint`, `test`, `spark-test`, `frontend`, path-filtered `docker`) must pass before merging into `main`.

## Evolving Data, Event, ML & API Contracts

All pipeline boundaries are versioned under [contracts/](contracts/README.md) and enforced by `tests/contracts/` in CI:

1. Update the relevant file under `contracts/` and keep [docs/data-dictionary.md](docs/data-dictionary.md) in sync in the **same PR**.
2. If you change any FastAPI route or Pydantic request/response schema under `inference/backend/`, regenerate the OpenAPI snapshot:
   ```bash
   uv run python scripts/export_openapi.py
   ```
3. Verify `uv run pytest -m contract` passes before opening the PR.

## Infrastructure Discipline

- All AWS resources created from Phase 1 onward are owned by Terraform (never by manual console edits).
- **Never commit** AWS credentials, `.env` files, `*.tfvars`, `*.tfstate*`, or `backend.hcl`.
- Run `terraform fmt -check -recursive infra` and `terraform validate` before opening any `infra/**` PR, and include a sanitized `terraform plan` summary in the PR description.
