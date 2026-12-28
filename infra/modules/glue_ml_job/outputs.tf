output "job_name" {
  description = "Name of the ML prepare Glue 5.0 job."
  value       = aws_glue_job.ml_prepare.name
}

output "job_arn" {
  description = "ARN of the ML prepare Glue 5.0 job."
  value       = aws_glue_job.ml_prepare.arn
}

output "dataset_prefix_s3_uri" {
  description = "S3 prefix where stratified ML Parquet splits are written."
  value       = local.output_dataset_uri
}

output "report_prefix_s3_uri" {
  description = "S3 prefix where ML preprocessing and drift JSON reports are written."
  value       = local.report_prefix_uri
}

output "log_group_name" {
  description = "CloudWatch log group name for the ML prepare Glue job."
  value       = aws_cloudwatch_log_group.ml_prepare.name
}

output "train_job_name" {
  description = "Name of the ML benchmark/training Glue 5.0 job."
  value       = aws_glue_job.ml_train.name
}

output "train_job_arn" {
  description = "ARN of the ML benchmark/training Glue 5.0 job."
  value       = aws_glue_job.ml_train.arn
}

output "benchmark_prefix_s3_uri" {
  description = "S3 prefix where benchmark reports and joblib artifacts are stored."
  value       = local.benchmark_prefix_uri
}

output "mlflow_prefix_s3_uri" {
  description = "S3 prefix where MLflow tracking metadata and artifacts are stored."
  value       = local.mlflow_prefix_uri
}
