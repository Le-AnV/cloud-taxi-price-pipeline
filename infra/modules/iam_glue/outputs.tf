output "role_arn" {
  description = "ARN of the Glue ETL IAM role."
  value       = aws_iam_role.glue_etl.arn
}

output "role_name" {
  description = "Name of the Glue ETL IAM role."
  value       = aws_iam_role.glue_etl.name
}
