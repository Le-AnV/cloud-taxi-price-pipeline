output "job_name" {
  description = "Name of the Bronze-to-Silver Glue 5.0 job."
  value       = aws_glue_job.bronze_to_silver.name
}

output "job_arn" {
  description = "ARN of the Bronze-to-Silver Glue 5.0 job."
  value       = aws_glue_job.bronze_to_silver.arn
}

output "script_s3_uri" {
  description = "S3 URI of the Bronze-to-Silver entrypoint script."
  value       = "s3://${var.data_lake_bucket_name}/${aws_s3_object.bronze_to_silver_script.key}"
}

output "package_s3_uri" {
  description = "S3 URI of the packaged taxi_etl library zip."
  value       = "s3://${var.data_lake_bucket_name}/${aws_s3_object.taxi_etl_package.key}"
}

output "log_group_name" {
  description = "CloudWatch log group name for the Bronze-to-Silver Glue job."
  value       = aws_cloudwatch_log_group.bronze_to_silver.name
}

output "dq_report_prefix_s3_uri" {
  description = "Default S3 prefix where Silver DQ report JSON files are written."
  value       = local.dq_prefix
}
