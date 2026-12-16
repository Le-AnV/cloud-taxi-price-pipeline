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
| `modules/iam_glue/` | Least-privilege IAM role `taxi-<env>-glue-etl` for Glue ETL jobs |
| `modules/budget/` | Monthly AWS Budgets cost alert ($10/month default) |
