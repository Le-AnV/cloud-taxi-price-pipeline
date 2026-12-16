output "silver_database_name" {
  description = "Glue Data Catalog database name for Silver."
  value       = aws_glue_catalog_database.silver.name
}

output "gold_database_name" {
  description = "Glue Data Catalog database name for Gold."
  value       = aws_glue_catalog_database.gold.name
}

output "silver_database_arn" {
  description = "Glue Data Catalog database ARN for Silver."
  value       = aws_glue_catalog_database.silver.arn
}

output "gold_database_arn" {
  description = "Glue Data Catalog database ARN for Gold."
  value       = aws_glue_catalog_database.gold.arn
}
