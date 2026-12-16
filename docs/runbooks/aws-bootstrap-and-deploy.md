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

## 3. Safe Teardown Order

1. Empty the data-lake S3 bucket (if destroying `envs/dev`).
2. Run `terraform destroy` in `infra/envs/dev`.
3. Only destroy `infra/bootstrap` last (after removing `prevent_destroy` if intentionally decommissioning).
