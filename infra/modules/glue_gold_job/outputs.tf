output "job_name" {
  description = "Name of the Silver-to-Gold Glue 5.0 job."
  value       = aws_glue_job.silver_to_gold.name
}

output "job_arn" {
  description = "ARN of the Silver-to-Gold Glue 5.0 job."
  value       = aws_glue_job.silver_to_gold.arn
}

output "script_s3_uri" {
  description = "S3 URI of the Silver-to-Gold entrypoint script."
  value       = "s3://${var.data_lake_bucket_name}/${aws_s3_object.silver_to_gold_script.key}"
}

output "seeds_prefix_s3_uri" {
  description = "S3 prefix where static Gold dimension seed CSVs are stored."
  value       = local.seeds_prefix
}

output "reconciliation_report_prefix_s3_uri" {
  description = "S3 prefix where Gold reconciliation report JSON files are written."
  value       = local.reconcile_prefix
}

output "log_group_name" {
  description = "CloudWatch log group name for the Silver-to-Gold Glue job."
  value       = aws_cloudwatch_log_group.silver_to_gold.name
}
