output "workgroup_name" {
  description = "Name of the Athena BI workgroup."
  value       = aws_athena_workgroup.taxi_bi.name
}

output "workgroup_arn" {
  description = "ARN of the Athena BI workgroup."
  value       = aws_athena_workgroup.taxi_bi.arn
}

output "results_s3_uri" {
  description = "S3 prefix where Athena query results are written."
  value       = local.results_s3_uri
}

output "bi_readonly_policy_arn" {
  description = "ARN of the read-only IAM policy for BI/Power BI users."
  value       = aws_iam_policy.bi_readonly.arn
}

output "named_query_ids" {
  description = "Map of starter Athena named query IDs."
  value = {
    gold_monthly_counts       = aws_athena_named_query.gold_monthly_counts.id
    silver_vs_gold_parity     = aws_athena_named_query.silver_vs_gold_parity.id
    silver_rejected_breakdown = aws_athena_named_query.silver_rejected_breakdown.id
  }
}
