data "aws_iam_policy_document" "sfn_assume_role" {
  statement {
    sid     = "StepFunctionsAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.aws_account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:states:${var.aws_region}:${var.aws_account_id}:stateMachine:taxi-${var.environment}-*"]
    }
  }
}

resource "aws_iam_role" "sfn_etl" {
  name               = "taxi-${var.environment}-sfn-etl"
  assume_role_policy = data.aws_iam_policy_document.sfn_assume_role.json
}

# trivy:ignore:AVD-AWS-0057 Step Functions vended log delivery APIs require Resource "*" per AWS documentation.
data "aws_iam_policy_document" "sfn_etl_policy" {
  statement {
    sid    = "GlueRunSyncedJobs"
    effect = "Allow"
    actions = [
      "glue:StartJobRun",
      "glue:GetJobRun",
      "glue:GetJobRuns",
      "glue:BatchStopJobRun",
    ]
    resources = [
      var.silver_glue_job_arn,
      var.gold_glue_job_arn,
    ]
  }

  statement {
    sid       = "S3ReadSilverDQReports"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.data_lake_bucket_arn}/silver/_dq_reports/*"]
  }

  statement {
    sid       = "SnsPublishAlerts"
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.etl_alerts.arn]
  }

  statement {
    sid    = "StepFunctionsCloudWatchLogDelivery"
    effect = "Allow"
    actions = [
      "logs:CreateLogDelivery",
      "logs:GetLogDelivery",
      "logs:UpdateLogDelivery",
      "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries",
      "logs:PutResourcePolicy",
      "logs:DescribeResourcePolicies",
      "logs:DescribeLogGroups",
    ]
    # Required by AWS Step Functions vended log delivery APIs.
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "sfn_etl" {
  name   = "taxi-${var.environment}-sfn-etl-policy"
  role   = aws_iam_role.sfn_etl.id
  policy = data.aws_iam_policy_document.sfn_etl_policy.json
}

data "aws_iam_policy_document" "eventbridge_assume_role" {
  statement {
    sid     = "EventBridgeAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.aws_account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:events:${var.aws_region}:${var.aws_account_id}:rule/taxi-${var.environment}-*"]
    }
  }
}

resource "aws_iam_role" "eventbridge_sfn" {
  name               = "taxi-${var.environment}-eventbridge-sfn"
  assume_role_policy = data.aws_iam_policy_document.eventbridge_assume_role.json
}

data "aws_iam_policy_document" "eventbridge_sfn_policy" {
  statement {
    sid       = "StartTaxiEtlStateMachine"
    effect    = "Allow"
    actions   = ["states:StartExecution"]
    resources = [aws_sfn_state_machine.taxi_etl.arn]
  }
}

resource "aws_iam_role_policy" "eventbridge_sfn" {
  name   = "taxi-${var.environment}-eventbridge-sfn-policy"
  role   = aws_iam_role.eventbridge_sfn.id
  policy = data.aws_iam_policy_document.eventbridge_sfn_policy.json
}

data "aws_iam_policy_document" "sfn_backfill_assume_role" {
  statement {
    sid     = "StepFunctionsBackfillAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.aws_account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:states:${var.aws_region}:${var.aws_account_id}:stateMachine:taxi-${var.environment}-etl-backfill"]
    }
  }
}

resource "aws_iam_role" "sfn_backfill" {
  name               = "taxi-${var.environment}-sfn-backfill"
  assume_role_policy = data.aws_iam_policy_document.sfn_backfill_assume_role.json
}

# trivy:ignore:AVD-AWS-0057 Step Functions vended log delivery APIs require Resource "*" per AWS documentation.
data "aws_iam_policy_document" "sfn_backfill_policy" {
  statement {
    sid       = "S3ListBronzeObjects"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [var.data_lake_bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["bronze/yellow_tripdata/*"]
    }
  }

  statement {
    sid     = "StartChildAndDistributedMapExecutions"
    effect  = "Allow"
    actions = ["states:StartExecution"]
    resources = [
      aws_sfn_state_machine.taxi_etl.arn,
      "arn:aws:states:${var.aws_region}:${var.aws_account_id}:stateMachine:taxi-${var.environment}-etl-backfill",
    ]
  }

  statement {
    sid    = "ManageChildExecutions"
    effect = "Allow"
    actions = [
      "states:DescribeExecution",
      "states:StopExecution",
    ]
    resources = [
      "arn:aws:states:${var.aws_region}:${var.aws_account_id}:execution:${local.state_machine_name}:*",
      "arn:aws:states:${var.aws_region}:${var.aws_account_id}:execution:taxi-${var.environment}-etl-backfill:*",
    ]
  }

  statement {
    sid    = "StepFunctionsSyncEventBridgeRule"
    effect = "Allow"
    actions = [
      "events:PutTargets",
      "events:PutRule",
      "events:DescribeRule",
    ]
    resources = [
      "arn:aws:events:${var.aws_region}:${var.aws_account_id}:rule/StepFunctionsGetEventsForStepFunctionsExecutionRule",
    ]
  }

  statement {
    sid       = "SnsPublishBackfillAlerts"
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.etl_alerts.arn]
  }

  statement {
    sid    = "StepFunctionsBackfillLogDelivery"
    effect = "Allow"
    actions = [
      "logs:CreateLogDelivery",
      "logs:GetLogDelivery",
      "logs:UpdateLogDelivery",
      "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries",
      "logs:PutResourcePolicy",
      "logs:DescribeResourcePolicies",
      "logs:DescribeLogGroups",
    ]
    # Required by AWS Step Functions vended log delivery APIs.
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "sfn_backfill" {
  name   = "taxi-${var.environment}-sfn-backfill-policy"
  role   = aws_iam_role.sfn_backfill.id
  policy = data.aws_iam_policy_document.sfn_backfill_policy.json
}
