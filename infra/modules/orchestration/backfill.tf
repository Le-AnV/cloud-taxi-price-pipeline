locals {
  backfill_state_machine_name = "taxi-${var.environment}-etl-backfill"
  backfill_asl_template_path  = "${local.repo_root}/infra/statemachine/taxi_etl_backfill.asl.json"
}

resource "aws_cloudwatch_log_group" "taxi_etl_backfill" {
  name              = "/aws/vendedlogs/states/${local.backfill_state_machine_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_sfn_state_machine" "taxi_etl_backfill" {
  name     = local.backfill_state_machine_name
  type     = "STANDARD"
  role_arn = aws_iam_role.sfn_backfill.arn

  definition = templatefile(local.backfill_asl_template_path, {
    data_lake_bucket_name      = var.data_lake_bucket_name
    taxi_etl_state_machine_arn = aws_sfn_state_machine.taxi_etl.arn
    sns_topic_arn              = aws_sns_topic.etl_alerts.arn
    backfill_max_concurrency   = var.backfill_max_concurrency
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.taxi_etl_backfill.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  depends_on = [
    aws_iam_role_policy.sfn_backfill,
    aws_cloudwatch_log_group.taxi_etl_backfill,
  ]
}
