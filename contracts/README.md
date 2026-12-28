# Pipeline & API Contracts

Versioned declarative contracts across all 5 boundaries of the NYC Yellow Taxi pipeline, validated automatically in CI by `uv run pytest -m contract` (see [tests/contracts/](../tests/contracts/test_bronze_silver_contracts.py)).

## Contract Inventory

| ID | File | Boundary | Purpose |
|---|---|---|---|
| **C1** | [bronze/yellow_tripdata_v1.yaml](bronze/yellow_tripdata_v1.yaml) | Raw TLC CSV → S3 Bronze | S3 key regex, 4 target files, CSV format, 19 raw columns & Silver mappings |
| **C2** | [silver/trips_v1.yaml](silver/trips_v1.yaml) | Bronze → Silver Iceberg | `trips_clean` & `trips_rejected` schemas, lineage columns, NYC validity bounds, `reject_reason` enum, DQ thresholds |
| **C3** | [gold/star_schema_v2.yaml](gold/star_schema_v2.yaml) | Silver → Gold Iceberg | Grain, `fact_trips`, 6 dimensions, FK integrity, `-1` unknown key rule, `trip_id` hash inputs, prohibited fact columns |
| **C4** | [events/s3_ingest_event.schema.json](events/s3_ingest_event.schema.json)<br/>[events/glue_job_dq_report.schema.json](events/glue_job_dq_report.schema.json) | EventBridge → Step Functions ↔ Glue | Draft 2020-12 JSON Schemas for S3 ingestion events and Glue DQ reports |
| **C5** | [ml/fare_features_v3.yaml](ml/fare_features_v3.yaml)<br/>[ml/fare_features_v2.yaml](ml/fare_features_v2.yaml) *(legacy)*<br/>[ml/model_manifest.schema.json](ml/model_manifest.schema.json)<br/>[api/openapi.v1.json](api/openapi.v1.json) | Gold / Training ↔ Registry ↔ FastAPI ↔ Frontend | Ordered 31 ML features (`taxi_features`) with units/types, S3 model `manifest.json` schema, and live FastAPI OpenAPI v1 snapshot |

## Versioning & Enforcement Rules

1. **Backward-compatible additions** (new optional field, new enum value) bump the minor version (`v1` stays `v1`; `version: "1.1.0"`).
2. **Breaking changes** (renaming/removing columns, changing units or grain) require a new major file (`*_v2.*`) and updating downstream consumers in the same PR.
3. **OpenAPI drift check:** Whenever FastAPI routes or Pydantic schemas change, regenerate the snapshot before pushing:
   ```bash
   uv run python scripts/export_openapi.py
   ```
   CI runs `uv run pytest -m contract`, which fails if `backend.app.app.openapi()` differs from `contracts/api/openapi.v1.json`.
