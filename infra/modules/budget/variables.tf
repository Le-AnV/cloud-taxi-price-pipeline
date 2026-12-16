variable "environment" {
  description = "Deployment environment name (e.g., dev)."
  type        = string
}

variable "monthly_limit_usd" {
  description = "Monthly AWS cost budget limit in USD."
  type        = number
  default     = 10
}

variable "budget_email" {
  description = "Email address to receive AWS Budgets alert notifications."
  type        = string
}
