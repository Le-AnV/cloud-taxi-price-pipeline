variable "environment" {
  description = "Environment name (e.g. dev)."
  type        = string
}

variable "aws_account_id" {
  description = "12-digit AWS account ID for confused-deputy trust conditions."
  type        = string
}

variable "aws_region" {
  description = "AWS region where orchestration resources are deployed."
  type        = string
}

variable "data_lake_bucket_name" {
  description = "Name of the S3 data-lake bucket emitting EventBridge events."
  type        = string
}

variable "data_lake_bucket_arn" {
  description = "ARN of the S3 data-lake bucket."
  type        = string
}

variable "silver_glue_job_name" {
  description = "Name of the Bronze-to-Silver Glue 5.0 job."
  type        = string
}

variable "silver_glue_job_arn" {
  description = "ARN of the Bronze-to-Silver Glue 5.0 job."
  type        = string
}

variable "gold_glue_job_name" {
  description = "Name of the Silver-to-Gold Glue 5.0 job."
  type        = string
}

variable "gold_glue_job_arn" {
  description = "ARN of the Silver-to-Gold Glue 5.0 job."
  type        = string
}

variable "alert_email" {
  description = "Email address subscribed to the SNS ETL alerts topic."
  type        = string
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days for Step Functions logs."
  type        = number
  default     = 14
}

variable "enable_eventbridge_rule" {
  description = "Whether the S3 Bronze Object Created EventBridge rule is enabled."
  type        = bool
  default     = true
}

variable "backfill_max_concurrency" {
  description = "Maximum concurrent executions in the Distributed Map backfill state machine (1-2)."
  type        = number
  default     = 1

  validation {
    condition     = var.backfill_max_concurrency >= 1 && var.backfill_max_concurrency <= 2
    error_message = "backfill_max_concurrency must be 1 or 2 to avoid Glue contention."
  }
}

variable "silver_database_name" {
  description = "Glue Data Catalog database name for Silver Iceberg tables."
  type        = string
}

variable "gold_database_name" {
  description = "Glue Data Catalog database name for Gold Iceberg tables and marts."
  type        = string
}

variable "athena_workgroup_name" {
  description = "Name of the cost-bounded Athena BI workgroup used for BuildMarts and maintenance."
  type        = string
}

variable "athena_workgroup_arn" {
  description = "ARN of the cost-bounded Athena BI workgroup."
  type        = string
}

variable "athena_results_prefix" {
  description = "S3 prefix inside the data-lake bucket for Athena query results."
  type        = string
  default     = "athena-results/"
}

variable "enable_maintenance_schedule" {
  description = "Whether the weekly EventBridge schedule for Iceberg OPTIMIZE/VACUUM is enabled."
  type        = bool
  default     = true
}

variable "maintenance_schedule_expression" {
  description = "EventBridge schedule expression for weekly Iceberg table maintenance."
  type        = string
  default     = "cron(0 3 ? * SUN *)"
}
