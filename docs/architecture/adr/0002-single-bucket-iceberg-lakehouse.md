# ADR 0002: Single-Bucket Apache Iceberg Lakehouse

- **Status:** Accepted
- **Date:** 2026-12-15

## Context
The legacy console-built pipeline wrote plain Parquet files to S3 using `coalesce(1)`, appended duplicate rows on re-runs, and lazily read-then-overwrote dimension paths in place. Creating separate S3 buckets per layer or enabling KMS CMKs and storage tiering adds unnecessary IAM and cost overhead for a 4-file course dataset (~47M rows).

## Decision
1. Provision **one Terraform-managed S3 data-lake bucket** (`taxi-<env>-lake-<account_id>`) organized by prefixes: `bronze/`, `silver/`, `gold/`, `reference/`, `scripts/`, `tmp/`, and `athena-results/`.
2. Use **SSE-S3 (`AES256` with S3 Bucket Key)**, Block Public Access, TLS-only bucket policy, and short noncurrent-version expiry (7 days default for Iceberg metadata churn; 90 days for `bronze/`). Avoid KMS CMK and IA/Glacier transitions.
3. Use **Apache Iceberg** backed by the **AWS Glue Data Catalog** (`taxi_silver` and `taxi_gold` databases) for Silver and Gold tables so jobs support ACID transactions, partition evolution, snapshot lineage, and idempotent `MERGE INTO` writes.
4. Do **not** register a `taxi_bronze` Glue database; Bronze remains immutable raw CSVs validated on read.

## Consequences
- Re-running Silver or Gold jobs produces identical row counts without duplicating fact rows or corrupting dimension tables.
- Iceberg snapshot IDs can be recorded in MLflow and model manifests in Phase 6 for reproducible training lineage.
- Legacy console bucket and resources remain untouched until the Phase 4 cutover.
