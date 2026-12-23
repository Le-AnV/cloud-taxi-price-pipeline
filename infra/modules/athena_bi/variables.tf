variable "environment" {
  description = "Environment name (e.g. dev)."
  type        = string
}

variable "aws_account_id" {
  description = "12-digit AWS account ID."
  type        = string
}

variable "aws_region" {
  description = "AWS region where Athena resources are deployed."
  type        = string
}

variable "data_lake_bucket_name" {
  description = "Name of the S3 data-lake bucket."
  type        = string
}

variable "data_lake_bucket_arn" {
  description = "ARN of the S3 data-lake bucket."
  type        = string
}

variable "silver_database_name" {
  description = "Glue Data Catalog database name for Silver."
  type        = string
}

variable "gold_database_name" {
  description = "Glue Data Catalog database name for Gold."
  type        = string
}

variable "bytes_scanned_cutoff_per_query" {
  description = "Enforced per-query byte scan limit for Athena (default 10 GiB)."
  type        = number
  default     = 10737418240

  validation {
    condition     = var.bytes_scanned_cutoff_per_query >= 10485760
    error_message = "bytes_scanned_cutoff_per_query must be at least 10 MiB (10485760 bytes)."
  }
}

variable "results_prefix" {
  description = "S3 prefix inside the data-lake bucket for Athena query results."
  type        = string
  default     = "athena-results/"
}
