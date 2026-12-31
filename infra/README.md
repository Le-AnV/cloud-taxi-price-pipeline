# Infrastructure (`infra/`)

Terraform configuration for the `cloud-taxi-price-pipeline` AWS Lakehouse foundation.

See [docs/runbooks/aws-bootstrap-and-deploy.md](../docs/runbooks/aws-bootstrap-and-deploy.md) for step-by-step bootstrap, deployment, and teardown instructions.

## Structure

| Path | Purpose |
|---|---|
| `bootstrap/` | One-time remote-state S3 bucket (`taxi-tfstate-<account_id>-<region>`) |
| `envs/dev/` | Dev environment root module using native S3 state locking (`use_lockfile = true`) |
| `modules/data_lake/` | Single S3 data-lake bucket (`taxi-<env>-lake-<account_id>`), TLS policy, lifecycle, EventBridge |
| `modules/glue_catalog/` | Glue Data Catalog databases `taxi_silver` and `taxi_gold` |
| `modules/iam_glue/` | Least-privilege IAM role `taxi-<env>-glue-etl` for Glue ETL and ML jobs (including scoped `models/*` access for datasets, MLflow, and model registry) |
| `modules/glue_silver_job/` | Glue 5.0 Bronze-to-Silver Iceberg job, packaged `taxi_etl.zip` & entrypoint script in `scripts/`, CloudWatch log group |
| `modules/glue_gold_job/` | Glue 5.0 Silver-to-Gold Star Schema v2 Iceberg job, static CSV seeds in `reference/`, CloudWatch log group |
| `modules/glue_ml_job/` | Glue 5.0 ML `prepare` (4×`G.1X`) & `train` (2×`G.2X`) jobs, packaged `taxi_features` + `taxi_ml` bundles, CloudWatch log groups |
| `modules/orchestration/` | EventBridge S3 Bronze rule, Step Functions `taxi-etl`, `taxi-etl-backfill` & weekly `taxi-iceberg-maintenance`, CloudWatch/Glue failure alarms, SNS email alerts & least-privilege IAM roles |
| `modules/athena_bi/` | Cost-bounded Athena v3 workgroup (`taxi-dev-bi`, 10 GiB scan cap, SSE-S3), read-only BI IAM policy & starter named queries |
| `modules/budget/` | Monthly AWS Budgets cost alert ($10/month default) |
| `statemachine/taxi_etl.asl.json` | Standard Step Functions ASL template (`ParseEvent` → Silver `.sync` → DQ Gate → Gold `.sync` → Athena `BuildMarts` → SNS) |
| `statemachine/taxi_etl_backfill.asl.json` | Distributed Map backfill ASL template iterating S3 Bronze keys (`MaxConcurrency=1–2`) |
| `statemachine/taxi_iceberg_maintenance.asl.json` | Scheduled weekly Athena `OPTIMIZE` + `VACUUM` ASL template across 7 Silver/Gold Iceberg tables |
