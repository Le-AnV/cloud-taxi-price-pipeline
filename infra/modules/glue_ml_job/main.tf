locals {
  repo_root            = abspath("${path.module}/../../..")
  job_name             = "taxi-${var.environment}-ml-prepare"
  script_key           = "scripts/ml_prepare.py"
  zip_key              = "scripts/taxi_ml.zip"
  output_dataset_uri   = "s3://${var.data_lake_bucket_name}/models/ml_datasets/latest/"
  report_prefix_uri    = "s3://${var.data_lake_bucket_name}/models/ml_reports/"
  benchmark_prefix_uri = "s3://${var.data_lake_bucket_name}/models/benchmarks/latest/"
  mlflow_prefix_uri    = "s3://${var.data_lake_bucket_name}/models/mlflow/"

  taxi_ml_py_files = sort([
    for f in fileset("${local.repo_root}/src/taxi_ml", "**/*.py") : f
    if !startswith(f, "__pycache__/") && !strcontains(f, "/__pycache__/")
  ])

  taxi_features_py_files = sort([
    for f in fileset("${local.repo_root}/src/taxi_features", "**/*.py") : f
    if !startswith(f, "__pycache__/") && !strcontains(f, "/__pycache__/")
  ])

  iceberg_spark_conf = join(" --conf ", [
    "spark.sql.extensions=org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
    "spark.sql.catalog.glue_catalog=org.apache.iceberg.spark.SparkCatalog",
    "spark.sql.catalog.glue_catalog.warehouse=s3://${var.data_lake_bucket_name}/gold/",
    "spark.sql.catalog.glue_catalog.catalog-impl=org.apache.iceberg.aws.glue.GlueCatalog",
    "spark.sql.catalog.glue_catalog.io-impl=org.apache.iceberg.aws.s3.S3FileIO",
  ])
}

data "archive_file" "taxi_ml" {
  type        = "zip"
  output_path = "${path.module}/.build/taxi_ml.zip"

  dynamic "source" {
    for_each = toset(local.taxi_ml_py_files)
    content {
      content  = file("${local.repo_root}/src/taxi_ml/${source.value}")
      filename = "taxi_ml/${source.value}"
    }
  }

  dynamic "source" {
    for_each = toset(local.taxi_features_py_files)
    content {
      content  = file("${local.repo_root}/src/taxi_features/${source.value}")
      filename = "taxi_features/${source.value}"
    }
  }
}

resource "aws_s3_object" "ml_prepare_script" {
  bucket                 = var.data_lake_bucket_name
  key                    = local.script_key
  source                 = "${local.repo_root}/src/taxi_ml/prepare.py"
  etag                   = filemd5("${local.repo_root}/src/taxi_ml/prepare.py")
  content_type           = "text/x-python"
  server_side_encryption = "AES256"
}

resource "aws_s3_object" "taxi_ml_package" {
  bucket                 = var.data_lake_bucket_name
  key                    = local.zip_key
  source                 = data.archive_file.taxi_ml.output_path
  etag                   = data.archive_file.taxi_ml.output_md5
  content_type           = "application/zip"
  server_side_encryption = "AES256"
}

resource "aws_cloudwatch_log_group" "ml_prepare" {
  name              = "/aws-glue/jobs/${local.job_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_glue_job" "ml_prepare" {
  name              = local.job_name
  description       = "Preprocess Gold Iceberg fact_trips into mart_ml_trip_features, PSI drift report, and stratified Parquet splits."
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
    script_location = "s3://${var.data_lake_bucket_name}/${aws_s3_object.ml_prepare_script.key}"
  }

  default_arguments = {
    "--job-language"                     = "python"
    "--job-bookmark-option"              = "job-bookmark-disable"
    "--datalake-formats"                 = "iceberg"
    "--extra-py-files"                   = "s3://${var.data_lake_bucket_name}/${aws_s3_object.taxi_ml_package.key}"
    "--conf"                             = local.iceberg_spark_conf
    "--TempDir"                          = "s3://${var.data_lake_bucket_name}/tmp/glue/"
    "--spark-event-logs-path"            = "s3://${var.data_lake_bucket_name}/tmp/spark-history/"
    "--enable-metrics"                   = "true"
    "--enable-continuous-cloudwatch-log" = "true"
    "--continuous-log-logGroup"          = aws_cloudwatch_log_group.ml_prepare.name
    "--enable-spark-ui"                  = "true"
    "--CATALOG_NAME"                     = "glue_catalog"
    "--GOLD_DATABASE"                    = var.gold_database_name
    "--FACT_TABLE"                       = var.fact_table_name
    "--MART_TABLE"                       = var.mart_table_name
    "--OUTPUT_DATASET_PREFIX"            = local.output_dataset_uri
    "--REPORT_PREFIX"                    = local.report_prefix_uri
    "--TRAIN_TARGET_ROWS"                = tostring(var.train_target_rows)
    "--VAL_TARGET_ROWS"                  = tostring(var.val_target_rows)
    "--TEST_TARGET_ROWS"                 = tostring(var.test_target_rows)
  }

  depends_on = [
    aws_s3_object.ml_prepare_script,
    aws_s3_object.taxi_ml_package,
    aws_cloudwatch_log_group.ml_prepare,
  ]
}

resource "aws_s3_object" "ml_train_script" {
  bucket                 = var.data_lake_bucket_name
  key                    = "scripts/ml_train.py"
  source                 = "${local.repo_root}/src/taxi_ml/train.py"
  etag                   = filemd5("${local.repo_root}/src/taxi_ml/train.py")
  content_type           = "text/x-python"
  server_side_encryption = "AES256"
}

resource "aws_cloudwatch_log_group" "ml_train" {
  name              = "/aws-glue/jobs/taxi-${var.environment}-ml-train"
  retention_in_days = var.log_retention_days
}

resource "aws_glue_job" "ml_train" {
  name              = "taxi-${var.environment}-ml-train"
  description       = "Run Phase 6 feature ablations, LightGBM/XGBoost/Huber benchmark, CQR quantiles, and segment evaluation."
  role_arn          = var.glue_role_arn
  glue_version      = "5.0"
  worker_type       = var.train_worker_type
  number_of_workers = var.train_number_of_workers
  timeout           = var.train_timeout_minutes
  max_retries       = 0

  execution_property {
    max_concurrent_runs = 1
  }

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${var.data_lake_bucket_name}/${aws_s3_object.ml_train_script.key}"
  }

  default_arguments = {
    "--job-language"                     = "python"
    "--job-bookmark-option"              = "job-bookmark-disable"
    "--additional-python-modules"        = "lightgbm==4.5.0,xgboost==2.1.3,scikit-learn==1.6.1,joblib==1.4.2,mlflow-skinny==2.19.0"
    "--extra-py-files"                   = "s3://${var.data_lake_bucket_name}/${aws_s3_object.taxi_ml_package.key}"
    "--TempDir"                          = "s3://${var.data_lake_bucket_name}/tmp/glue/"
    "--enable-metrics"                   = "true"
    "--enable-continuous-cloudwatch-log" = "true"
    "--continuous-log-logGroup"          = aws_cloudwatch_log_group.ml_train.name
    "--dataset-dir"                      = local.output_dataset_uri
    "--output-dir"                       = local.benchmark_prefix_uri
    "--mode"                             = "benchmark"
    "--enable-mlflow"                    = "true"
    "--mlflow-s3-prefix"                 = local.mlflow_prefix_uri
    "--mlflow-experiment"                = "nyc-taxi-fare-prediction"
  }

  depends_on = [
    aws_s3_object.ml_train_script,
    aws_s3_object.taxi_ml_package,
    aws_cloudwatch_log_group.ml_train,
  ]
}
