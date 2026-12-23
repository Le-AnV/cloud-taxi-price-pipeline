locals {
  repo_root  = abspath("${path.module}/../../..")
  job_name   = "taxi-${var.environment}-bronze-to-silver"
  script_key = "scripts/bronze_to_silver.py"
  zip_key    = "scripts/taxi_etl.zip"
  dq_prefix  = "s3://${var.data_lake_bucket_name}/silver/_dq_reports/"

  taxi_etl_py_files = sort([
    for f in fileset("${local.repo_root}/src/taxi_etl", "**/*.py") : f
    if !startswith(f, "__pycache__/") && !strcontains(f, "/__pycache__/")
  ])

  bundled_contract_files = [
    "bronze/yellow_tripdata_v1.yaml",
    "silver/trips_v1.yaml",
    "gold/star_schema_v2.yaml",
  ]

  iceberg_spark_conf = join(" --conf ", [
    "spark.sql.extensions=org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
    "spark.sql.catalog.glue_catalog=org.apache.iceberg.spark.SparkCatalog",
    "spark.sql.catalog.glue_catalog.warehouse=s3://${var.data_lake_bucket_name}/silver/",
    "spark.sql.catalog.glue_catalog.catalog-impl=org.apache.iceberg.aws.glue.GlueCatalog",
    "spark.sql.catalog.glue_catalog.io-impl=org.apache.iceberg.aws.s3.S3FileIO",
  ])
}

data "archive_file" "taxi_etl" {
  type        = "zip"
  output_path = "${path.module}/.build/taxi_etl.zip"

  dynamic "source" {
    for_each = toset(local.taxi_etl_py_files)
    content {
      content  = file("${local.repo_root}/src/taxi_etl/${source.value}")
      filename = "taxi_etl/${source.value}"
    }
  }

  dynamic "source" {
    for_each = toset(local.bundled_contract_files)
    content {
      content  = file("${local.repo_root}/contracts/${source.value}")
      filename = "taxi_etl/_contracts/${source.value}"
    }
  }
}

resource "aws_s3_object" "bronze_to_silver_script" {
  bucket                 = var.data_lake_bucket_name
  key                    = local.script_key
  source                 = "${local.repo_root}/src/taxi_etl/bronze_to_silver/job.py"
  etag                   = filemd5("${local.repo_root}/src/taxi_etl/bronze_to_silver/job.py")
  content_type           = "text/x-python"
  server_side_encryption = "AES256"
}

resource "aws_s3_object" "taxi_etl_package" {
  bucket                 = var.data_lake_bucket_name
  key                    = local.zip_key
  source                 = data.archive_file.taxi_etl.output_path
  etag                   = data.archive_file.taxi_etl.output_md5
  content_type           = "application/zip"
  server_side_encryption = "AES256"
}

resource "aws_cloudwatch_log_group" "bronze_to_silver" {
  name              = "/aws-glue/jobs/${local.job_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_glue_job" "bronze_to_silver" {
  name              = local.job_name
  description       = "Bronze CSV to Silver Apache Iceberg (trips_clean + trips_rejected) with DQ report emission."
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
    script_location = "s3://${var.data_lake_bucket_name}/${aws_s3_object.bronze_to_silver_script.key}"
  }

  default_arguments = {
    "--job-language"                     = "python"
    "--job-bookmark-option"              = "job-bookmark-disable"
    "--datalake-formats"                 = "iceberg"
    "--additional-python-modules"        = "PyYAML>=6.0,<7.0"
    "--extra-py-files"                   = "s3://${var.data_lake_bucket_name}/${aws_s3_object.taxi_etl_package.key}"
    "--conf"                             = local.iceberg_spark_conf
    "--TempDir"                          = "s3://${var.data_lake_bucket_name}/tmp/glue/"
    "--spark-event-logs-path"            = "s3://${var.data_lake_bucket_name}/tmp/spark-history/"
    "--enable-metrics"                   = "true"
    "--enable-continuous-cloudwatch-log" = "true"
    "--continuous-log-logGroup"          = aws_cloudwatch_log_group.bronze_to_silver.name
    "--enable-spark-ui"                  = "true"
    "--CATALOG_NAME"                     = "glue_catalog"
    "--SILVER_DATABASE"                  = var.silver_database_name
    "--CLEAN_TABLE"                      = var.clean_table_name
    "--REJECTED_TABLE"                   = var.rejected_table_name
    "--DQ_REPORT_PATH"                   = local.dq_prefix
    "--VALIDATE_BRONZE_KEY"              = tostring(var.validate_bronze_key)
  }

  depends_on = [
    aws_s3_object.bronze_to_silver_script,
    aws_s3_object.taxi_etl_package,
    aws_cloudwatch_log_group.bronze_to_silver,
  ]
}
