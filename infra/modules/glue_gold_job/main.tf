locals {
  repo_root          = abspath("${path.module}/../../..")
  job_name           = "taxi-${var.environment}-silver-to-gold"
  script_key         = "scripts/silver_to_gold.py"
  seeds_prefix       = "s3://${var.data_lake_bucket_name}/reference/"
  reconcile_prefix   = "s3://${var.data_lake_bucket_name}/gold/_dq_reports/"
  static_seed_tables = toset(["dim_vendor.csv", "dim_payment_type.csv", "dim_rate_code.csv"])

  iceberg_spark_conf = join(" --conf ", [
    "spark.sql.extensions=org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
    "spark.sql.catalog.glue_catalog=org.apache.iceberg.spark.SparkCatalog",
    "spark.sql.catalog.glue_catalog.warehouse=s3://${var.data_lake_bucket_name}/gold/",
    "spark.sql.catalog.glue_catalog.catalog-impl=org.apache.iceberg.aws.glue.GlueCatalog",
    "spark.sql.catalog.glue_catalog.io-impl=org.apache.iceberg.aws.s3.S3FileIO",
  ])
}

resource "aws_s3_object" "silver_to_gold_script" {
  bucket                 = var.data_lake_bucket_name
  key                    = local.script_key
  source                 = "${local.repo_root}/src/taxi_etl/silver_to_gold/job.py"
  etag                   = filemd5("${local.repo_root}/src/taxi_etl/silver_to_gold/job.py")
  content_type           = "text/x-python"
  server_side_encryption = "AES256"
}

resource "aws_s3_object" "static_dim_seeds" {
  for_each = local.static_seed_tables

  bucket                 = var.data_lake_bucket_name
  key                    = "reference/${each.value}"
  source                 = "${local.repo_root}/seeds/${each.value}"
  etag                   = filemd5("${local.repo_root}/seeds/${each.value}")
  content_type           = "text/csv"
  server_side_encryption = "AES256"
}

resource "aws_cloudwatch_log_group" "silver_to_gold" {
  name              = "/aws-glue/jobs/${local.job_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_glue_job" "silver_to_gold" {
  name              = local.job_name
  description       = "Silver Iceberg to Gold Star Schema v2 (fact_trips + 6 dims) with RI & reconciliation checks."
  role_arn          = var.glue_role_arn
  glue_version      = "5.0"
  worker_type       = var.worker_type
  number_of_workers = var.number_of_workers
  timeout           = var.timeout_minutes
  max_retries       = 0

  execution_property {
    max_concurrent_runs = var.max_concurrent_runs
  }

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${var.data_lake_bucket_name}/${aws_s3_object.silver_to_gold_script.key}"
  }

  default_arguments = {
    "--job-language"                     = "python"
    "--job-bookmark-option"              = "job-bookmark-disable"
    "--datalake-formats"                 = "iceberg"
    "--additional-python-modules"        = "PyYAML>=6.0,<7.0"
    "--extra-py-files"                   = var.taxi_etl_package_s3_uri
    "--conf"                             = local.iceberg_spark_conf
    "--TempDir"                          = "s3://${var.data_lake_bucket_name}/tmp/glue/"
    "--spark-event-logs-path"            = "s3://${var.data_lake_bucket_name}/tmp/spark-history/"
    "--enable-metrics"                   = "true"
    "--enable-continuous-cloudwatch-log" = "true"
    "--continuous-log-logGroup"          = aws_cloudwatch_log_group.silver_to_gold.name
    "--enable-spark-ui"                  = "true"
    "--CATALOG_NAME"                     = "glue_catalog"
    "--SILVER_DATABASE"                  = var.silver_database_name
    "--GOLD_DATABASE"                    = var.gold_database_name
    "--FACT_TABLE"                       = var.fact_table_name
    "--SEEDS_PATH"                       = local.seeds_prefix
    "--RECONCILIATION_REPORT_PATH"       = local.reconcile_prefix
  }

  depends_on = [
    aws_s3_object.silver_to_gold_script,
    aws_s3_object.static_dim_seeds,
    aws_cloudwatch_log_group.silver_to_gold,
  ]
}
