output "data_lake_bucket_name" {
  description = "Name of the dev S3 data-lake bucket."
  value       = module.data_lake.bucket_name
}

output "data_lake_bucket_arn" {
  description = "ARN of the dev S3 data-lake bucket."
  value       = module.data_lake.bucket_arn
}

output "silver_database_name" {
  description = "Glue Data Catalog database name for Silver."
  value       = module.glue_catalog.silver_database_name
}

output "gold_database_name" {
  description = "Glue Data Catalog database name for Gold."
  value       = module.glue_catalog.gold_database_name
}

output "glue_etl_role_arn" {
  description = "ARN of the Glue ETL IAM role."
  value       = module.iam_glue.role_arn
}

output "budget_name" {
  description = "Name of the monthly AWS cost budget."
  value       = module.budget.budget_name
}

output "silver_glue_job_name" {
  description = "Name of the Bronze-to-Silver Glue 5.0 job."
  value       = module.glue_silver_job.job_name
}

output "silver_glue_job_arn" {
  description = "ARN of the Bronze-to-Silver Glue 5.0 job."
  value       = module.glue_silver_job.job_arn
}

output "silver_dq_report_prefix_s3_uri" {
  description = "S3 prefix where Silver DQ report JSON files are written."
  value       = module.glue_silver_job.dq_report_prefix_s3_uri
}

output "silver_glue_log_group_name" {
  description = "CloudWatch log group name for the Bronze-to-Silver Glue job."
  value       = module.glue_silver_job.log_group_name
}

output "gold_glue_job_name" {
  description = "Name of the Silver-to-Gold Glue 5.0 job."
  value       = module.glue_gold_job.job_name
}

output "gold_glue_job_arn" {
  description = "ARN of the Silver-to-Gold Glue 5.0 job."
  value       = module.glue_gold_job.job_arn
}

output "gold_reconciliation_report_prefix_s3_uri" {
  description = "S3 prefix where Gold reconciliation report JSON files are written."
  value       = module.glue_gold_job.reconciliation_report_prefix_s3_uri
}

output "gold_glue_log_group_name" {
  description = "CloudWatch log group name for the Silver-to-Gold Glue job."
  value       = module.glue_gold_job.log_group_name
}
