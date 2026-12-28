locals {
  maintenance_state_machine_name = "taxi-${var.environment}-iceberg-maintenance"
  maintenance_schedule_rule_name = "taxi-${var.environment}-iceberg-maintenance-weekly"
  maintenance_asl_template_path  = "${local.repo_root}/infra/statemachine/taxi_iceberg_maintenance.asl.json"
}

resource "aws_cloudwatch_log_group" "taxi_iceberg_maintenance" {
  name              = "/aws/vendedlogs/states/${local.maintenance_state_machine_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_sfn_state_machine" "taxi_iceberg_maintenance" {
  name     = local.maintenance_state_machine_name
  type     = "STANDARD"
  role_arn = aws_iam_role.sfn_maintenance.arn

  definition = templatefile(local.maintenance_asl_template_path, {
    silver_database_name  = var.silver_database_name
    gold_database_name    = var.gold_database_name
    athena_workgroup_name = var.athena_workgroup_name
    sns_topic_arn         = aws_sns_topic.etl_alerts.arn
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.taxi_iceberg_maintenance.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  depends_on = [
    aws_iam_role_policy.sfn_maintenance,
    aws_cloudwatch_log_group.taxi_iceberg_maintenance,
  ]
}

resource "aws_cloudwatch_event_rule" "iceberg_maintenance_schedule" {
  name                = local.maintenance_schedule_rule_name
  description         = "Trigger weekly Athena OPTIMIZE and VACUUM maintenance on Silver/Gold Iceberg tables."
  schedule_expression = var.maintenance_schedule_expression
  state               = var.enable_maintenance_schedule ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "iceberg_maintenance_sfn" {
  rule      = aws_cloudwatch_event_rule.iceberg_maintenance_schedule.name
  target_id = "taxi-iceberg-maintenance-state-machine"
  arn       = aws_sfn_state_machine.taxi_iceberg_maintenance.arn
  role_arn  = aws_iam_role.eventbridge_sfn.arn
  input     = jsonencode({})

  retry_policy {
    maximum_event_age_in_seconds = 3600
    maximum_retry_attempts       = 2
  }
}
