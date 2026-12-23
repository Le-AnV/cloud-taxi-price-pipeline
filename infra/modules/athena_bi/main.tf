locals {
  workgroup_name  = "taxi-${var.environment}-bi"
  results_s3_uri  = "s3://${var.data_lake_bucket_name}/${var.results_prefix}"
  results_arn     = "${var.data_lake_bucket_arn}/${var.results_prefix}*"
  catalog_arn     = "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:catalog"
  silver_db_arn   = "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:database/${var.silver_database_name}"
  gold_db_arn     = "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:database/${var.gold_database_name}"
  silver_tbls_arn = "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:table/${var.silver_database_name}/*"
  gold_tbls_arn   = "arn:aws:glue:${var.aws_region}:${var.aws_account_id}:table/${var.gold_database_name}/*"
}

resource "aws_athena_workgroup" "taxi_bi" {
  name          = local.workgroup_name
  description   = "Cost-bounded Athena v3 workgroup for NYC Yellow Taxi BI and analytics."
  state         = "ENABLED"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = var.bytes_scanned_cutoff_per_query

    engine_version {
      selected_engine_version = "Athena engine version 3"
    }

    result_configuration {
      output_location = local.results_s3_uri

      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}

data "aws_iam_policy_document" "bi_readonly" {
  statement {
    sid    = "AthenaWorkgroupQueryExecution"
    effect = "Allow"
    actions = [
      "athena:BatchGetNamedQuery",
      "athena:BatchGetQueryExecution",
      "athena:GetNamedQuery",
      "athena:GetQueryExecution",
      "athena:GetQueryResults",
      "athena:GetQueryResultsStream",
      "athena:GetWorkGroup",
      "athena:ListNamedQueries",
      "athena:StartQueryExecution",
      "athena:StopQueryExecution",
    ]
    resources = [aws_athena_workgroup.taxi_bi.arn]
  }

  statement {
    sid    = "GlueCatalogReadOnly"
    effect = "Allow"
    actions = [
      "glue:GetDatabase",
      "glue:GetDatabases",
      "glue:GetTable",
      "glue:GetTables",
      "glue:GetPartition",
      "glue:GetPartitions",
      "glue:BatchGetPartition",
    ]
    resources = [
      local.catalog_arn,
      local.silver_db_arn,
      local.gold_db_arn,
      local.silver_tbls_arn,
      local.gold_tbls_arn,
    ]
  }

  statement {
    sid       = "S3LakeBucketLocation"
    effect    = "Allow"
    actions   = ["s3:GetBucketLocation"]
    resources = [var.data_lake_bucket_arn]
  }

  statement {
    sid     = "S3ListQueryPrefixes"
    effect  = "Allow"
    actions = ["s3:ListBucket"]

    resources = [var.data_lake_bucket_arn]

    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values = [
        "gold/*",
        "silver/*",
        "${var.results_prefix}*",
      ]
    }
  }

  statement {
    sid     = "S3ReadIcebergLayers"
    effect  = "Allow"
    actions = ["s3:GetObject"]
    resources = [
      "${var.data_lake_bucket_arn}/gold/*",
      "${var.data_lake_bucket_arn}/silver/*",
    ]
  }

  statement {
    sid    = "S3AthenaResultsReadWrite"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:AbortMultipartUpload",
    ]
    resources = [local.results_arn]
  }
}

resource "aws_iam_policy" "bi_readonly" {
  name        = "taxi-${var.environment}-athena-bi-readonly"
  description = "Read-only Athena BI access scoped to taxi-bi workgroup and Silver/Gold Glue databases."
  policy      = data.aws_iam_policy_document.bi_readonly.json
}

resource "aws_athena_named_query" "gold_monthly_counts" {
  name        = "gold_monthly_row_counts"
  description = "Row count and total fare check per month in Gold fact_trips."
  workgroup   = aws_athena_workgroup.taxi_bi.id
  database    = var.gold_database_name

  query = <<-SQL
    SELECT
      date_format(pickup_datetime, '%Y-%m') AS year_month,
      COUNT(*) AS trip_count,
      ROUND(SUM(total_amount), 2) AS total_amount_usd
    FROM ${var.gold_database_name}.fact_trips
    GROUP BY 1
    ORDER BY 1;
  SQL
}

resource "aws_athena_named_query" "silver_vs_gold_parity" {
  name        = "silver_vs_gold_row_parity"
  description = "Verify Silver trips_clean and Gold fact_trips row counts match by month."
  workgroup   = aws_athena_workgroup.taxi_bi.id
  database    = var.gold_database_name

  query = <<-SQL
    WITH silver AS (
      SELECT date_format(pickup_datetime, '%Y-%m') AS ym, COUNT(*) AS cnt
      FROM ${var.silver_database_name}.trips_clean
      GROUP BY 1
    ),
    gold AS (
      SELECT date_format(pickup_datetime, '%Y-%m') AS ym, COUNT(*) AS cnt
      FROM ${var.gold_database_name}.fact_trips
      GROUP BY 1
    )
    SELECT
      COALESCE(s.ym, g.ym) AS year_month,
      s.cnt AS silver_rows,
      g.cnt AS gold_rows,
      (s.cnt = g.cnt) AS matches
    FROM silver s
    FULL OUTER JOIN gold g ON s.ym = g.ym
    ORDER BY 1;
  SQL
}

resource "aws_athena_named_query" "silver_rejected_breakdown" {
  name        = "silver_rejected_reason_breakdown"
  description = "Count quarantined Silver rows grouped by reject_reason."
  workgroup   = aws_athena_workgroup.taxi_bi.id
  database    = var.silver_database_name

  query = <<-SQL
    SELECT
      reject_reason,
      COUNT(*) AS rejected_rows
    FROM ${var.silver_database_name}.trips_rejected
    GROUP BY 1
    ORDER BY 2 DESC;
  SQL
}
