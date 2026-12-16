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
