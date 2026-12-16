variable "environment" {
  description = "Deployment environment name (e.g., dev)."
  type        = string
}

variable "aws_account_id" {
  description = "12-digit AWS account ID."
  type        = string
}

variable "force_destroy" {
  description = "Allow Terraform to destroy non-empty bucket (use false outside ephemeral tests)."
  type        = bool
  default     = false
}
