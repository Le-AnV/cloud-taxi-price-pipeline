variable "environment" {
  description = "Deployment environment name (e.g. dev)."
  type        = string
}

variable "data_lake_bucket_name" {
  description = "Name of the S3 data-lake bucket storing scripts, Bronze/Silver data, and DQ reports."
  type        = string
}

variable "glue_role_arn" {
  description = "IAM role ARN assumed by the Glue Bronze-to-Silver ETL job."
  type        = string
}

variable "silver_database_name" {
  description = "Glue Data Catalog database name for Silver Iceberg tables."
  type        = string
  default     = "taxi_silver"
}

variable "clean_table_name" {
  description = "Silver Iceberg table name for validated clean trips."
  type        = string
  default     = "trips_clean"
}

variable "rejected_table_name" {
  description = "Silver Iceberg table name for quarantined rejected trips."
  type        = string
  default     = "trips_rejected"
}

variable "worker_type" {
  description = "Glue worker type (free-tier cost guardrail: G.1X)."
  type        = string
  default     = "G.1X"

  validation {
    condition     = contains(["G.1X", "G.2X"], var.worker_type)
    error_message = "worker_type must be G.1X or G.2X."
  }
}

variable "number_of_workers" {
  description = "Number of Glue workers (minimum 2 for Glue 5.0 G.1X)."
  type        = number
  default     = 2

  validation {
    condition     = var.number_of_workers >= 2 && var.number_of_workers <= 4
    error_message = "number_of_workers must be between 2 and 4 to enforce free-tier cost guardrails."
  }
}

variable "timeout_minutes" {
  description = "Glue job timeout in minutes."
  type        = number
  default     = 30

  validation {
    condition     = var.timeout_minutes >= 5 && var.timeout_minutes <= 60
    error_message = "timeout_minutes must be between 5 and 60."
  }
}

variable "max_concurrent_runs" {
  description = "Maximum concurrent runs of the Silver Glue job."
  type        = number
  default     = 1

  validation {
    condition     = var.max_concurrent_runs >= 1 && var.max_concurrent_runs <= 2
    error_message = "max_concurrent_runs must be 1 or 2."
  }
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days for the Silver Glue job."
  type        = number
  default     = 14
}

variable "validate_bronze_key" {
  description = "Whether the Glue job enforces Bronze S3 key regex validation by default."
  type        = bool
  default     = true
}
