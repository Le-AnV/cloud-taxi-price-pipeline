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

output "etl_state_machine_name" {
  description = "Name of the taxi-etl Step Functions state machine."
  value       = module.orchestration.state_machine_name
}

output "etl_state_machine_arn" {
  description = "ARN of the taxi-etl Step Functions state machine."
  value       = module.orchestration.state_machine_arn
}

output "etl_alerts_topic_arn" {
  description = "ARN of the SNS topic for ETL success/failure alerts."
  value       = module.orchestration.sns_topic_arn
}

output "bronze_ingest_eventbridge_rule_name" {
  description = "Name of the EventBridge rule triggering taxi-etl from S3 Bronze."
  value       = module.orchestration.eventbridge_rule_name
}

output "etl_state_machine_log_group_name" {
  description = "CloudWatch log group name for the taxi-etl state machine."
  value       = module.orchestration.log_group_name
}

output "etl_backfill_state_machine_name" {
  description = "Name of the Distributed Map backfill Step Functions state machine."
  value       = module.orchestration.backfill_state_machine_name
}

output "etl_backfill_state_machine_arn" {
  description = "ARN of the Distributed Map backfill Step Functions state machine."
  value       = module.orchestration.backfill_state_machine_arn
}

output "etl_sfn_failed_alarm_name" {
  description = "Name of the CloudWatch alarm for taxi-etl ExecutionsFailed."
  value       = module.orchestration.sfn_failed_alarm_name
}

output "etl_backfill_failed_alarm_name" {
  description = "Name of the CloudWatch alarm for taxi-etl-backfill ExecutionsFailed."
  value       = module.orchestration.backfill_failed_alarm_name
}

output "glue_failure_eventbridge_rule_name" {
  description = "Name of the EventBridge rule routing Glue job failures to SNS."
  value       = module.orchestration.glue_failure_eventbridge_rule_name
}

output "athena_bi_workgroup_name" {
  description = "Name of the cost-bounded Athena BI workgroup."
  value       = module.athena_bi.workgroup_name
}

output "athena_bi_results_s3_uri" {
  description = "S3 prefix where Athena BI query results are stored."
  value       = module.athena_bi.results_s3_uri
}

output "athena_bi_readonly_policy_arn" {
  description = "ARN of the read-only IAM policy for BI/Power BI access."
  value       = module.athena_bi.bi_readonly_policy_arn
}

output "iceberg_maintenance_state_machine_name" {
  description = "Name of the weekly Iceberg maintenance Step Functions state machine."
  value       = module.orchestration.iceberg_maintenance_state_machine_name
}

output "iceberg_maintenance_state_machine_arn" {
  description = "ARN of the weekly Iceberg maintenance Step Functions state machine."
  value       = module.orchestration.iceberg_maintenance_state_machine_arn
}

output "iceberg_maintenance_schedule_rule_name" {
  description = "Name of the EventBridge schedule rule triggering weekly Iceberg maintenance."
  value       = module.orchestration.iceberg_maintenance_schedule_rule_name
}

output "iceberg_maintenance_failed_alarm_name" {
  description = "Name of the CloudWatch alarm for taxi-iceberg-maintenance ExecutionsFailed."
  value       = module.orchestration.iceberg_maintenance_failed_alarm_name
}

output "ml_prepare_glue_job_name" {
  description = "Name of the ML feature preparation Glue 5.0 job."
  value       = module.glue_ml_job.job_name
}

output "ml_prepare_dataset_prefix_s3_uri" {
  description = "S3 prefix where stratified ML Parquet splits are written."
  value       = module.glue_ml_job.dataset_prefix_s3_uri
}

output "ml_prepare_report_prefix_s3_uri" {
  description = "S3 prefix where ML preprocessing and drift JSON reports are written."
  value       = module.glue_ml_job.report_prefix_s3_uri
}

output "ml_train_glue_job_name" {
  description = "Name of the ML benchmark/training Glue 5.0 job."
  value       = module.glue_ml_job.train_job_name
}

output "ml_benchmark_prefix_s3_uri" {
  description = "S3 prefix where benchmark reports and joblib artifacts are stored."
  value       = module.glue_ml_job.benchmark_prefix_s3_uri
}

output "mlflow_prefix_s3_uri" {
  description = "S3 prefix where MLflow tracking metadata and artifacts are stored."
  value       = module.glue_ml_job.mlflow_prefix_s3_uri
}
