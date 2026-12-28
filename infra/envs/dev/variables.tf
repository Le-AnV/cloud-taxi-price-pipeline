variable "aws_account_id" {
  description = "12-digit AWS account ID allowed for deployment."
  type        = string

  validation {
    condition     = can(regex("^\\d{12}$", var.aws_account_id))
    error_message = "aws_account_id must be a 12-digit AWS account ID."
  }
}

variable "aws_region" {
  description = "AWS region for dev infrastructure."
  type        = string
  default     = "us-east-1"
}

variable "project" {
  description = "Project tag value."
  type        = string
  default     = "cloud-taxi-price-pipeline"
}

variable "environment" {
  description = "Environment name."
  type        = string
  default     = "dev"
}

variable "budget_email" {
  description = "Email address for AWS Budgets alerts."
  type        = string
}

variable "monthly_limit_usd" {
  description = "Monthly AWS cost budget limit in USD."
  type        = number
  default     = 10
}

variable "alert_email" {
  description = "Optional email override for Step Functions ETL SNS alerts; defaults to budget_email."
  type        = string
  default     = null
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
}

variable "athena_bytes_scanned_cutoff" {
  description = "Enforced per-query byte scan limit for Athena taxi-bi workgroup (default 10 GiB)."
  type        = number
  default     = 10737418240
}

variable "enable_maintenance_schedule" {
  description = "Whether the weekly EventBridge schedule for Iceberg OPTIMIZE/VACUUM is enabled."
  type        = bool
  default     = true
}

variable "maintenance_schedule_expression" {
  description = "EventBridge schedule expression for weekly Iceberg maintenance."
  type        = string
  default     = "cron(0 3 ? * SUN *)"
}
