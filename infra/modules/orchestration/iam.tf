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
    sid    = "AthenaExecuteMartQueries"
    effect = "Allow"
    actions = [
      "athena:BatchGetQueryExecution",
      "athena:GetDataCatalog",
      "athena:GetQueryExecution",
      "athena:GetQueryResults",
      "athena:GetWorkGroup",
      "athena:StartQueryExecution",
      "athena:StopQueryExecution",
    ]
    resources = [
      var.athena_workgroup_arn,
      "arn:aws:athena:${var.aws_region}:${var.aws_account_id}:datacatalog/AwsDataCatalog",
    ]
  }

  statement {
    sid    = "GlueCatalogGoldMarts"
    effect = "Allow"
    actions = [
      "glue:CreateTable",
      "glue:DeleteTable",
      "glue:GetDatabase",
      "glue:GetDatabases",
      "glue:GetPartition",
      "glue:GetPartitions",
      "glue:GetTable",
      "glue:GetTables",
      "glue:UpdateTable",
    ]
    resources = [
      "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:catalog",
      "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:database/${var.gold_database_name}",
      "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:table/${var.gold_database_name}/*",
    ]
  }

  statement {
    sid       = "S3GetBucketLocationForAthena"
    effect    = "Allow"
    actions   = ["s3:GetBucketLocation"]
    resources = [var.data_lake_bucket_arn]
  }

  statement {
    sid     = "S3ListGoldAndAthenaResults"
    effect  = "Allow"
    actions = ["s3:ListBucket"]

    resources = [var.data_lake_bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values = [
        "gold/*",
        "${var.athena_results_prefix}*",
      ]
    }
  }

  statement {
    sid       = "S3ReadGoldForMarts"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${var.data_lake_bucket_arn}/gold/*"]
  }

  statement {
    sid    = "S3WriteGoldMartsAndAthenaResults"
    effect = "Allow"
    actions = [
      "s3:AbortMultipartUpload",
      "s3:DeleteObject",
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = [
      "${var.data_lake_bucket_arn}/gold/marts/*",
      "${var.data_lake_bucket_arn}/${var.athena_results_prefix}*",
    ]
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
    sid     = "StartTaxiStateMachines"
    effect  = "Allow"
    actions = ["states:StartExecution"]
    resources = [
      aws_sfn_state_machine.taxi_etl.arn,
      aws_sfn_state_machine.taxi_iceberg_maintenance.arn,
    ]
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

data "aws_iam_policy_document" "sfn_maintenance_assume_role" {
  statement {
    sid     = "StepFunctionsMaintenanceAssumeRole"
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
      values   = ["arn:aws:states:${var.aws_region}:${var.aws_account_id}:stateMachine:taxi-${var.environment}-iceberg-maintenance"]
    }
  }
}

resource "aws_iam_role" "sfn_maintenance" {
  name               = "taxi-${var.environment}-sfn-maintenance"
  assume_role_policy = data.aws_iam_policy_document.sfn_maintenance_assume_role.json
}

# trivy:ignore:AVD-AWS-0057 Step Functions vended log delivery APIs require Resource "*" per AWS documentation.
data "aws_iam_policy_document" "sfn_maintenance_policy" {
  statement {
    sid    = "AthenaExecuteMaintenanceQueries"
    effect = "Allow"
    actions = [
      "athena:BatchGetQueryExecution",
      "athena:GetDataCatalog",
      "athena:GetQueryExecution",
      "athena:GetQueryResults",
      "athena:GetWorkGroup",
      "athena:StartQueryExecution",
      "athena:StopQueryExecution",
    ]
    resources = [
      var.athena_workgroup_arn,
      "arn:aws:athena:${var.aws_region}:${var.aws_account_id}:datacatalog/AwsDataCatalog",
    ]
  }

  statement {
    sid    = "GlueCatalogSilverGoldMaintenance"
    effect = "Allow"
    actions = [
      "glue:GetDatabase",
      "glue:GetDatabases",
      "glue:GetPartition",
      "glue:GetPartitions",
      "glue:GetTable",
      "glue:GetTables",
      "glue:UpdateTable",
    ]
    resources = [
      "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:catalog",
      "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:database/${var.silver_database_name}",
      "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:database/${var.gold_database_name}",
      "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:table/${var.silver_database_name}/*",
      "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:table/${var.gold_database_name}/*",
    ]
  }

  statement {
    sid       = "S3GetBucketLocationForMaintenance"
    effect    = "Allow"
    actions   = ["s3:GetBucketLocation"]
    resources = [var.data_lake_bucket_arn]
  }

  statement {
    sid     = "S3ListMaintenancePrefixes"
    effect  = "Allow"
    actions = ["s3:ListBucket"]

    resources = [var.data_lake_bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values = [
        "silver/*",
        "gold/*",
        "${var.athena_results_prefix}*",
      ]
    }
  }

  statement {
    sid    = "S3ReadWriteIcebergMaintenance"
    effect = "Allow"
    actions = [
      "s3:AbortMultipartUpload",
      "s3:DeleteObject",
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = [
      "${var.data_lake_bucket_arn}/silver/*",
      "${var.data_lake_bucket_arn}/gold/*",
      "${var.data_lake_bucket_arn}/${var.athena_results_prefix}*",
    ]
  }

  statement {
    sid       = "SnsPublishMaintenanceAlerts"
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.etl_alerts.arn]
  }

  statement {
    sid    = "StepFunctionsMaintenanceLogDelivery"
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

resource "aws_iam_role_policy" "sfn_maintenance" {
  name   = "taxi-${var.environment}-sfn-maintenance-policy"
  role   = aws_iam_role.sfn_maintenance.id
  policy = data.aws_iam_policy_document.sfn_maintenance_policy.json
}
