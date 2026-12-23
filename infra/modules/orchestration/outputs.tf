output "state_machine_name" {
  description = "Name of the taxi-etl Step Functions state machine."
  value       = aws_sfn_state_machine.taxi_etl.name
}

output "state_machine_arn" {
  description = "ARN of the taxi-etl Step Functions state machine."
  value       = aws_sfn_state_machine.taxi_etl.arn
}

output "sns_topic_arn" {
  description = "ARN of the SNS topic for ETL success/failure alerts."
  value       = aws_sns_topic.etl_alerts.arn
}

output "eventbridge_rule_name" {
  description = "Name of the EventBridge rule triggering taxi-etl from S3 Bronze."
  value       = aws_cloudwatch_event_rule.bronze_ingest.name
}

output "eventbridge_rule_arn" {
  description = "ARN of the EventBridge rule triggering taxi-etl from S3 Bronze."
  value       = aws_cloudwatch_event_rule.bronze_ingest.arn
}

output "sfn_role_arn" {
  description = "ARN of the Step Functions execution IAM role."
  value       = aws_iam_role.sfn_etl.arn
}

output "eventbridge_role_arn" {
  description = "ARN of the EventBridge target IAM role."
  value       = aws_iam_role.eventbridge_sfn.arn
}

output "log_group_name" {
  description = "CloudWatch log group name for the taxi-etl state machine."
  value       = aws_cloudwatch_log_group.taxi_etl.name
}
