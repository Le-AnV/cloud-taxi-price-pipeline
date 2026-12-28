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

output "backfill_state_machine_name" {
  description = "Name of the Distributed Map backfill Step Functions state machine."
  value       = aws_sfn_state_machine.taxi_etl_backfill.name
}

output "backfill_state_machine_arn" {
  description = "ARN of the Distributed Map backfill Step Functions state machine."
  value       = aws_sfn_state_machine.taxi_etl_backfill.arn
}

output "backfill_role_arn" {
  description = "ARN of the backfill Step Functions execution IAM role."
  value       = aws_iam_role.sfn_backfill.arn
}

output "sfn_failed_alarm_name" {
  description = "Name of the CloudWatch alarm for taxi-etl ExecutionsFailed."
  value       = aws_cloudwatch_metric_alarm.sfn_taxi_etl_failed.alarm_name
}

output "backfill_failed_alarm_name" {
  description = "Name of the CloudWatch alarm for taxi-etl-backfill ExecutionsFailed."
  value       = aws_cloudwatch_metric_alarm.sfn_backfill_failed.alarm_name
}

output "glue_failure_eventbridge_rule_name" {
  description = "Name of the EventBridge rule routing Glue job failures to SNS."
  value       = aws_cloudwatch_event_rule.glue_job_failure.name
}

output "iceberg_maintenance_state_machine_name" {
  description = "Name of the weekly Iceberg maintenance Step Functions state machine."
  value       = aws_sfn_state_machine.taxi_iceberg_maintenance.name
}

output "iceberg_maintenance_state_machine_arn" {
  description = "ARN of the weekly Iceberg maintenance Step Functions state machine."
  value       = aws_sfn_state_machine.taxi_iceberg_maintenance.arn
}

output "iceberg_maintenance_schedule_rule_name" {
  description = "Name of the EventBridge schedule rule triggering weekly Iceberg maintenance."
  value       = aws_cloudwatch_event_rule.iceberg_maintenance_schedule.name
}

output "iceberg_maintenance_failed_alarm_name" {
  description = "Name of the CloudWatch alarm for taxi-iceberg-maintenance ExecutionsFailed."
  value       = aws_cloudwatch_metric_alarm.sfn_maintenance_failed.alarm_name
}

output "maintenance_role_arn" {
  description = "ARN of the Iceberg maintenance Step Functions execution IAM role."
  value       = aws_iam_role.sfn_maintenance.arn
}
