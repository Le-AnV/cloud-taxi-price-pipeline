data "aws_iam_policy_document" "etl_alerts_topic_policy" {
  statement {
    sid     = "AllowCloudWatchAlarmsPublish"
    effect  = "Allow"
    actions = ["sns:Publish"]

    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }

    resources = [aws_sns_topic.etl_alerts.arn]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.aws_account_id]
    }
  }

  statement {
    sid     = "AllowGlueFailureEventBridgePublish"
    effect  = "Allow"
    actions = ["sns:Publish"]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    resources = [aws_sns_topic.etl_alerts.arn]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.aws_account_id]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.glue_job_failure.arn]
    }
  }
}

resource "aws_sns_topic_policy" "etl_alerts" {
  arn    = aws_sns_topic.etl_alerts.arn
  policy = data.aws_iam_policy_document.etl_alerts_topic_policy.json
}

resource "aws_cloudwatch_metric_alarm" "sfn_taxi_etl_failed" {
  alarm_name          = "taxi-${var.environment}-etl-sfn-failed"
  alarm_description   = "Triggers when the taxi-etl Step Functions state machine records a failed execution."
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    StateMachineArn = aws_sfn_state_machine.taxi_etl.arn
  }

  alarm_actions = [aws_sns_topic.etl_alerts.arn]
  ok_actions    = []
}

resource "aws_cloudwatch_metric_alarm" "sfn_backfill_failed" {
  alarm_name          = "taxi-${var.environment}-etl-backfill-sfn-failed"
  alarm_description   = "Triggers when the taxi-etl-backfill Step Functions state machine records a failed execution."
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    StateMachineArn = aws_sfn_state_machine.taxi_etl_backfill.arn
  }

  alarm_actions = [aws_sns_topic.etl_alerts.arn]
  ok_actions    = []
}

resource "aws_cloudwatch_metric_alarm" "sfn_maintenance_failed" {
  alarm_name          = "taxi-${var.environment}-iceberg-maintenance-sfn-failed"
  alarm_description   = "Triggers when the taxi-iceberg-maintenance Step Functions state machine records a failed execution."
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    StateMachineArn = aws_sfn_state_machine.taxi_iceberg_maintenance.arn
  }

  alarm_actions = [aws_sns_topic.etl_alerts.arn]
  ok_actions    = []
}

resource "aws_cloudwatch_metric_alarm" "glue_silver_failed_tasks" {
  alarm_name          = "taxi-${var.environment}-glue-silver-failed-tasks"
  alarm_description   = "Triggers when the Bronze-to-Silver Glue job reports failed Spark tasks."
  namespace           = "Glue"
  metric_name         = "glue.driver.aggregate.numFailedTasks"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    JobName  = var.silver_glue_job_name
    JobRunId = "ALL"
    Type     = "count"
  }

  alarm_actions = [aws_sns_topic.etl_alerts.arn]
  ok_actions    = []
}

resource "aws_cloudwatch_metric_alarm" "glue_gold_failed_tasks" {
  alarm_name          = "taxi-${var.environment}-glue-gold-failed-tasks"
  alarm_description   = "Triggers when the Silver-to-Gold Glue job reports failed Spark tasks."
  namespace           = "Glue"
  metric_name         = "glue.driver.aggregate.numFailedTasks"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    JobName  = var.gold_glue_job_name
    JobRunId = "ALL"
    Type     = "count"
  }

  alarm_actions = [aws_sns_topic.etl_alerts.arn]
  ok_actions    = []
}

resource "aws_cloudwatch_event_rule" "glue_job_failure" {
  name        = "taxi-${var.environment}-glue-job-failure"
  description = "Route Silver/Gold Glue job FAILED, TIMEOUT, and ERROR state changes to SNS."

  event_pattern = jsonencode({
    source      = ["aws.glue"]
    detail-type = ["Glue Job State Change"]
    detail = {
      jobName = [
        var.silver_glue_job_name,
        var.gold_glue_job_name,
      ]
      state = [
        "FAILED",
        "TIMEOUT",
        "ERROR",
      ]
    }
  })
}

resource "aws_cloudwatch_event_target" "glue_job_failure_sns" {
  rule      = aws_cloudwatch_event_rule.glue_job_failure.name
  target_id = "etl-alerts-sns"
  arn       = aws_sns_topic.etl_alerts.arn
}
