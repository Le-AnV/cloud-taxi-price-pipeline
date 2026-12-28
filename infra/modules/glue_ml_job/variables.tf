variable "environment" {
  description = "Deployment environment name (e.g. dev)."
  type        = string
}

variable "data_lake_bucket_name" {
  description = "Name of the S3 data-lake bucket storing scripts, Gold tables, and ML datasets."
  type        = string
}

variable "glue_role_arn" {
  description = "IAM role ARN assumed by the Glue ML prepare job."
  type        = string
}

variable "gold_database_name" {
  description = "Glue Data Catalog database name for Gold Iceberg tables."
  type        = string
  default     = "taxi_gold"
}

variable "fact_table_name" {
  description = "Gold Iceberg fact table name."
  type        = string
  default     = "fact_trips"
}

variable "mart_table_name" {
  description = "Gold Iceberg ML feature mart table name."
  type        = string
  default     = "mart_ml_trip_features"
}

variable "train_target_rows" {
  description = "Target stratified sample size for the training split."
  type        = number
  default     = 2500000
}

variable "val_target_rows" {
  description = "Target stratified sample size for the validation split."
  type        = number
  default     = 500000
}

variable "test_target_rows" {
  description = "Target stratified sample size for each test split."
  type        = number
  default     = 500000
}

variable "worker_type" {
  description = "Glue worker type (cost guardrail: G.1X or G.2X)."
  type        = string
  default     = "G.1X"

  validation {
    condition     = contains(["G.1X", "G.2X"], var.worker_type)
    error_message = "worker_type must be G.1X or G.2X."
  }
}

variable "number_of_workers" {
  description = "Number of Glue workers (2 to 4 for dev budget guardrail)."
  type        = number
  default     = 4

  validation {
    condition     = var.number_of_workers >= 2 && var.number_of_workers <= 4
    error_message = "number_of_workers must be between 2 and 4 to enforce dev cost guardrails."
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
  description = "Maximum concurrent runs of the ML prepare Glue job."
  type        = number
  default     = 1

  validation {
    condition     = var.max_concurrent_runs >= 1 && var.max_concurrent_runs <= 2
    error_message = "max_concurrent_runs must be 1 or 2."
  }
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days for the ML prepare Glue job."
  type        = number
  default     = 14
}

variable "train_worker_type" {
  description = "Glue worker type for ML training job (G.2X gives 32 GB driver RAM)."
  type        = string
  default     = "G.2X"

  validation {
    condition     = contains(["G.1X", "G.2X"], var.train_worker_type)
    error_message = "train_worker_type must be G.1X or G.2X."
  }
}

variable "train_number_of_workers" {
  description = "Number of Glue workers for ML training (2 to 4 dev guardrail)."
  type        = number
  default     = 2

  validation {
    condition     = var.train_number_of_workers >= 2 && var.train_number_of_workers <= 4
    error_message = "train_number_of_workers must be between 2 and 4."
  }
}

variable "train_timeout_minutes" {
  description = "Glue ML training job timeout in minutes."
  type        = number
  default     = 45

  validation {
    condition     = var.train_timeout_minutes >= 5 && var.train_timeout_minutes <= 60
    error_message = "train_timeout_minutes must be between 5 and 60."
  }
}
