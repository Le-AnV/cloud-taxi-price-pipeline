module "data_lake" {
  source = "../../modules/data_lake"

  environment    = var.environment
  aws_account_id = var.aws_account_id
}

module "glue_catalog" {
  source = "../../modules/glue_catalog"

  data_lake_bucket_name = module.data_lake.bucket_name
}

module "iam_glue" {
  source = "../../modules/iam_glue"

  environment          = var.environment
  aws_account_id       = var.aws_account_id
  aws_region           = var.aws_region
  data_lake_bucket_arn = module.data_lake.bucket_arn
  silver_database_name = module.glue_catalog.silver_database_name
  gold_database_name   = module.glue_catalog.gold_database_name
}

module "budget" {
  source = "../../modules/budget"

  environment       = var.environment
  monthly_limit_usd = var.monthly_limit_usd
  budget_email      = var.budget_email
}

module "glue_silver_job" {
  source = "../../modules/glue_silver_job"

  environment           = var.environment
  data_lake_bucket_name = module.data_lake.bucket_name
  glue_role_arn         = module.iam_glue.role_arn
  silver_database_name  = module.glue_catalog.silver_database_name
}

module "glue_gold_job" {
  source = "../../modules/glue_gold_job"

  environment             = var.environment
  data_lake_bucket_name   = module.data_lake.bucket_name
  glue_role_arn           = module.iam_glue.role_arn
  taxi_etl_package_s3_uri = module.glue_silver_job.package_s3_uri
  silver_database_name    = module.glue_catalog.silver_database_name
  gold_database_name      = module.glue_catalog.gold_database_name
}

module "orchestration" {
  source = "../../modules/orchestration"

  environment                     = var.environment
  aws_account_id                  = var.aws_account_id
  aws_region                      = var.aws_region
  data_lake_bucket_name           = module.data_lake.bucket_name
  data_lake_bucket_arn            = module.data_lake.bucket_arn
  silver_database_name            = module.glue_catalog.silver_database_name
  gold_database_name              = module.glue_catalog.gold_database_name
  athena_workgroup_name           = module.athena_bi.workgroup_name
  athena_workgroup_arn            = module.athena_bi.workgroup_arn
  silver_glue_job_name            = module.glue_silver_job.job_name
  silver_glue_job_arn             = module.glue_silver_job.job_arn
  gold_glue_job_name              = module.glue_gold_job.job_name
  gold_glue_job_arn               = module.glue_gold_job.job_arn
  alert_email                     = coalesce(var.alert_email, var.budget_email)
  enable_eventbridge_rule         = var.enable_eventbridge_rule
  backfill_max_concurrency        = var.backfill_max_concurrency
  enable_maintenance_schedule     = var.enable_maintenance_schedule
  maintenance_schedule_expression = var.maintenance_schedule_expression
}

module "athena_bi" {
  source = "../../modules/athena_bi"

  environment                    = var.environment
  aws_account_id                 = var.aws_account_id
  aws_region                     = var.aws_region
  data_lake_bucket_name          = module.data_lake.bucket_name
  data_lake_bucket_arn           = module.data_lake.bucket_arn
  silver_database_name           = module.glue_catalog.silver_database_name
  gold_database_name             = module.glue_catalog.gold_database_name
  bytes_scanned_cutoff_per_query = var.athena_bytes_scanned_cutoff
}

module "glue_ml_job" {
  source = "../../modules/glue_ml_job"

  environment           = var.environment
  data_lake_bucket_name = module.data_lake.bucket_name
  glue_role_arn         = module.iam_glue.role_arn
  gold_database_name    = module.glue_catalog.gold_database_name
}
