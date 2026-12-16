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
