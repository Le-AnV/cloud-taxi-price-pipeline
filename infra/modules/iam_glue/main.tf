data "aws_iam_policy_document" "glue_assume_role" {
  statement {
    sid     = "GlueServiceAssumeRole"
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["glue.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.aws_account_id]
    }
  }
}

resource "aws_iam_role" "glue_etl" {
  name               = "taxi-${var.environment}-glue-etl"
  assume_role_policy = data.aws_iam_policy_document.glue_assume_role.json
}

data "aws_iam_policy_document" "glue_etl_policy" {
  statement {
    sid       = "S3GetLakeBucketLocation"
    effect    = "Allow"
    actions   = ["s3:GetBucketLocation"]
    resources = [var.data_lake_bucket_arn]
  }

  statement {
    sid     = "S3ListLakePrefixes"
    effect  = "Allow"
    actions = ["s3:ListBucket"]

    resources = [var.data_lake_bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values = [
        "bronze/*",
        "reference/*",
        "scripts/*",
        "silver/*",
        "gold/*",
        "models/*",
        "tmp/*",
      ]
    }
  }

  statement {
    sid     = "S3ReadImmutableInputs"
    effect  = "Allow"
    actions = ["s3:GetObject"]

    resources = [
      "${var.data_lake_bucket_arn}/bronze/*",
      "${var.data_lake_bucket_arn}/reference/*",
      "${var.data_lake_bucket_arn}/scripts/*",
    ]
  }

  statement {
    sid    = "S3ReadWriteLakehouseLayers"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:AbortMultipartUpload",
    ]

    resources = [
      "${var.data_lake_bucket_arn}/silver/*",
      "${var.data_lake_bucket_arn}/gold/*",
      "${var.data_lake_bucket_arn}/models/*",
      "${var.data_lake_bucket_arn}/tmp/*",
    ]
  }

  statement {
    sid    = "GlueCatalogScoped"
    effect = "Allow"
    actions = [
      "glue:GetDatabase",
      "glue:GetDatabases",
      "glue:GetTable",
      "glue:GetTables",
      "glue:CreateTable",
      "glue:UpdateTable",
      "glue:DeleteTable",
      "glue:GetPartition",
      "glue:GetPartitions",
      "glue:CreatePartition",
      "glue:UpdatePartition",
      "glue:DeletePartition",
      "glue:BatchCreatePartition",
      "glue:BatchDeletePartition",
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
    sid    = "GlueCloudWatchLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
    ]

    resources = [
      "arn:aws:logs:${var.aws_region}:${var.aws_account_id}:log-group:/aws-glue/*",
    ]
  }

  statement {
    sid       = "GlueCloudWatchMetrics"
    effect    = "Allow"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["Glue"]
    }
  }
}

resource "aws_iam_role_policy" "glue_etl" {
  name   = "taxi-${var.environment}-glue-etl-policy"
  role   = aws_iam_role.glue_etl.id
  policy = data.aws_iam_policy_document.glue_etl_policy.json
}
