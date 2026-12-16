variable "environment" {
  description = "Deployment environment name (e.g., dev)."
  type        = string
}

variable "aws_account_id" {
  description = "12-digit AWS account ID."
  type        = string
}

variable "aws_region" {
  description = "AWS region for Glue and CloudWatch Logs ARNs."
  type        = string
}

variable "data_lake_bucket_arn" {
  description = "ARN of the S3 data-lake bucket."
  type        = string
}

variable "silver_database_name" {
  description = "Glue database name for Silver."
  type        = string
}

variable "gold_database_name" {
  description = "Glue database name for Gold."
  type        = string
}
