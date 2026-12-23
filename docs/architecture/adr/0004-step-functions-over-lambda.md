# ADR 0004: Step Functions Over S3-Triggered Lambdas

- **Status:** Accepted
- **Date:** 2026-12-15

## Context
The legacy pipeline used two S3-triggered Lambda functions (`src/triggers_legacy/`) that only read `event["Records"][0]`, had no retry/backoff for Glue `ConcurrentRunsExceededException`, no data-quality gate between Silver and Gold, no failure alerting, and no structured backfill workflow.

## Decision
1. Enable **S3 → EventBridge** notifications on the Terraform-managed data-lake bucket.
2. Replace both Lambda triggers with an **AWS Step Functions** Standard state machine (`taxi-etl`):
   `ParseEvent` → `BronzeToSilver` (`glue:startJobRun.sync`) → `DataQualityGate` (`Choice`) → `SilverToGold` (`.sync`) → `BuildMarts` (Athena `.sync`) → `NotifySuccess` / `NotifyFailure` (SNS).
3. Add a separate backfill state machine (Distributed Map over `bronze/` keys with `MaxConcurrency=1–2`) for reprocessing the 4 historical files cleanly.
4. Legacy `src/triggers_legacy/` and `src/glue/` were kept isolated until the Phase 4 Task 4 cutover, then retired from the repository while console resources are decommissioned manually per the runbook.

## Consequences
- End-to-end execution history, retries, DQ failures, and SNS alerts are managed declaratively in ASL JSON and Terraform.
- Stays within AWS Free Tier for low-volume batch runs (4 files) with zero idle Lambda maintenance.
