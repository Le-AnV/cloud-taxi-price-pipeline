# Runbook: AWS Bootstrap & Terraform Deploy

## Prerequisites

- **Terraform `>= 1.11`** (`terraform version`)
- **AWS CLI v2** configured with a non-root IAM identity (`export AWS_PROFILE=<profile>` and `aws sts get-caller-identity`)
- **12-digit AWS Account ID** and **budget alert email**

## 1. Bootstrap Remote State (`infra/bootstrap`)

Run once per AWS account to create the S3 state bucket:

```bash
cd infra/bootstrap
terraform init
terraform apply -var="aws_account_id=<ACCOUNT_ID>"
```

After the bucket exists, add a `backend "s3"` block in `infra/bootstrap/backend.tf` (git-ignored or committed once bucket name is finalized) and migrate local state into S3:

```bash
terraform init -migrate-state
```

## 2. Deploy `infra/envs/dev`

Create git-ignored local config files from the examples:

```bash
cd infra/envs/dev
cp backend.hcl.example backend.hcl
cp terraform.tfvars.example terraform.tfvars
# Edit backend.hcl (bucket = "taxi-tfstate-<ACCOUNT_ID>-us-east-1")
# Edit terraform.tfvars (aws_account_id, budget_email)
```

Initialize, review plan, apply, and verify idempotency:

```bash
terraform init -backend-config=backend.hcl
terraform plan
terraform apply
terraform plan   # Expected: "No changes. Your infrastructure matches the configuration."
```

> **Important:** Open the AWS Budgets confirmation email and confirm the SNS/email subscription so alerts are delivered.

## 3. Run the Bronze → Silver Glue 5.0 Job & Inspect DQ Reports

After `terraform apply` provisions `taxi-dev-bronze-to-silver` and uploads `scripts/bronze_to_silver.py` + `scripts/taxi_etl.zip`, trigger a batch run for each of the 4 Bronze files (one at a time, since `MaxConcurrentRuns = 1`):

```bash
LAKE_BUCKET="$(terraform -chdir=infra/envs/dev output -raw data_lake_bucket_name)"
JOB_NAME="$(terraform -chdir=infra/envs/dev output -raw silver_glue_job_name)"

aws glue start-job-run \
  --job-name "$JOB_NAME" \
  --arguments "{
    \"--INPUT_PATH\": \"s3://${LAKE_BUCKET}/bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv\",
    \"--BATCH_ID\": \"2016-02-run-001\"
  }"
```

Inspect the emitted DQ report JSON (conforming to [glue_job_dq_report.schema.json](../../contracts/events/glue_job_dq_report.schema.json)):

```bash
aws s3 cp "s3://${LAKE_BUCKET}/silver/_dq_reports/2016-02-run-001.json" -
```

## 4. Run the Silver → Gold Glue 5.0 Job & Inspect Reconciliation

After Silver has loaded target months, run `taxi-dev-silver-to-gold` (loads static seed dims from `reference/`, builds `dim_date`/`dim_time`/`dim_location`, merges `fact_trips`, and asserts zero orphan FKs + count/amount parity):

```bash
GOLD_JOB_NAME="$(terraform -chdir=infra/envs/dev output -raw gold_glue_job_name)"

aws glue start-job-run \
  --job-name "$GOLD_JOB_NAME" \
  --arguments '{
    "--BATCH_MONTHS": "2015-01,2016-01,2016-02,2016-03",
    "--BATCH_ID": "gold-backfill-001"
  }'

aws s3 cp "s3://${LAKE_BUCKET}/gold/_dq_reports/gold-backfill-001.json" -
```

## 5. Event-Driven Orchestration (`taxi-dev-etl` Step Functions)

After applying the `orchestration` module:

1. **Confirm the SNS email subscription** (`taxi-dev-etl-alerts`) in the inbox configured by `alert_email` (defaults to `budget_email`) so success/failure alerts are delivered.
2. **Test the state machine** directly (without re-uploading a multi-GB CSV):

```bash
SFN_ARN="$(terraform -chdir=infra/envs/dev output -raw etl_state_machine_arn)"

aws stepfunctions start-execution \
  --state-machine-arn "$SFN_ARN" \
  --name "smoke-2016-02-001" \
  --input "{
    \"bucket\": \"${LAKE_BUCKET}\",
    \"key\": \"bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv\",
    \"size\": 1954892104,
    \"etag\": \"manual-smoke-test\",
    \"event_time\": \"2026-12-23T14:00:00Z\"
  }"
```

Uploading a new `.csv` or `.parquet` object under `bronze/yellow_tripdata/` automatically triggers the EventBridge rule (`taxi-dev-bronze-ingest`) and runs `ParseEvent → BronzeToSilver → ReadDQReport → DataQualityGate → SilverToGold → EnsureTripEnrichedView → PrepareMartParams → BuildMarts → SNS`.

3. **Run a full historical backfill** (reprocesses all Bronze files sequentially via Distributed Map, `MaxConcurrency = 1`):

```bash
BACKFILL_ARN="$(terraform -chdir=infra/envs/dev output -raw etl_backfill_state_machine_arn)"

aws stepfunctions start-execution \
  --state-machine-arn "$BACKFILL_ARN" \
  --name "backfill-4-months-001" \
  --input '{"prefix": "bronze/yellow_tripdata/"}'
```

CloudWatch alarms (`taxi-dev-etl-sfn-failed`, `taxi-dev-etl-backfill-sfn-failed`, and Glue failed-task alarms) plus the EventBridge rule `taxi-dev-glue-job-failure` publish failure notifications directly to the `taxi-dev-etl-alerts` SNS topic.

### Cutover & Legacy Console Decommission Checklist

Complete these owner-side steps once `taxi-dev-etl-backfill` finishes cleanly:

1. **Reconcile row counts** across all 4 months (`2015-01`, `2016-01`, `2016-02`, `2016-03`) in Athena:
   - Confirm `trips_clean + trips_rejected == rows_in` from each `silver/_dq_reports/*.json`.
   - Confirm `fact_trips` count matches `trips_clean` and zero orphan FKs from `gold/_dq_reports/*.json`.
2. **Test failure alerting**: trigger a controlled test execution with an invalid key (or temporarily lower threshold) and confirm the SNS failure email arrives.
3. **Decommission legacy console-built resources** (non-Terraform):
   - Remove old S3 event notification triggers on the legacy bucket (`nyc-yellow-taxi-data-lake`).
   - Delete the 2 legacy Lambda trigger functions.
   - Delete the legacy Glue crawler and old Parquet Glue jobs.
   - Archive or remove legacy bucket data only after verifying Gold parity.

## 6. Athena BI Workgroup (`taxi-dev-bi`), Marts & Maintenance

After applying the `athena_bi` and `orchestration` modules:
- Select workgroup **`taxi-dev-bi`** in the Athena console (Engine v3, SSE-S3 results under `s3://<lake>/athena-results/`, **10 GiB** enforced per-query scan limit).
- Run the starter saved queries (`gold_monthly_row_counts`, `silver_vs_gold_row_parity`, `silver_rejected_reason_breakdown`) to verify data parity across loaded months.
- Attach `athena_bi_readonly_policy_arn` to any IAM user/role used by Power BI ODBC so BI access stays strictly read-only on `taxi_silver`/`taxi_gold`.

### Bootstrap, Rebuild & Reconcile Analytics Marts

```bash
# Bootstrap vw_trip_enriched + 4 Iceberg mart DDLs, load all 4 months, and reconcile
uv run --group etl python scripts/run_athena_marts.py \
  --bootstrap \
  --months 2015-01,2016-01,2016-02,2016-03 \
  --reconcile

# Reconcile existing marts against Gold fact_trips
uv run --group etl python scripts/run_athena_marts.py --reconcile
```

### Weekly Iceberg Maintenance (`taxi-dev-iceberg-maintenance`)

`taxi-dev-iceberg-maintenance` runs automatically every **Sunday at 03:00 UTC** (`cron(0 3 ? * SUN *)`) via EventBridge to execute `OPTIMIZE ... REWRITE DATA USING BIN_PACK` and `VACUUM` serially across the 7 Silver/Gold Iceberg tables. To trigger a manual run:

```bash
MAINT_ARN="$(terraform -chdir=infra/envs/dev output -raw iceberg_maintenance_state_machine_arn)"
aws stepfunctions start-execution \
  --state-machine-arn "$MAINT_ARN" \
  --name "maint-manual-001" \
  --input '{}'
```

See [Athena Cost Benchmarks & Iceberg Maintenance](../bi/athena-cost-and-maintenance.md) and [Power BI & Athena BI Guide](../bi/powerbi-athena-guide.md) for measured scan costs and dashboard setup.

## 7. Safe Teardown Order

1. Empty the data-lake S3 bucket (if destroying `envs/dev`).
2. Run `terraform destroy` in `infra/envs/dev`.
3. Only destroy `infra/bootstrap` last (after removing `prevent_destroy` if intentionally decommissioning).
