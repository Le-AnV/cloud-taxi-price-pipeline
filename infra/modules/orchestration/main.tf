locals {
  repo_root             = abspath("${path.module}/../../..")
  state_machine_name    = "taxi-${var.environment}-etl"
  sns_topic_name        = "taxi-${var.environment}-etl-alerts"
  eventbridge_rule_name = "taxi-${var.environment}-bronze-ingest"
  asl_template_path     = "${local.repo_root}/infra/statemachine/taxi_etl.asl.json"
  athena_sql_dir        = "${local.repo_root}/sql/athena"

  vw_trip_enriched_sql = replace(
    trimspace(file("${local.athena_sql_dir}/vw_trip_enriched.sql")),
    "$${gold_database}",
    var.gold_database_name,
  )
  mart_daily_kpi_ddl_sql = replace(
    replace(
      trimspace(file("${local.athena_sql_dir}/ddl/mart_daily_kpi.sql")),
      "$${gold_database}",
      var.gold_database_name,
    ),
    "$${data_lake_bucket}",
    var.data_lake_bucket_name,
  )
  mart_hourly_demand_ddl_sql = replace(
    replace(
      trimspace(file("${local.athena_sql_dir}/ddl/mart_hourly_demand.sql")),
      "$${gold_database}",
      var.gold_database_name,
    ),
    "$${data_lake_bucket}",
    var.data_lake_bucket_name,
  )
  mart_payment_mix_ddl_sql = replace(
    replace(
      trimspace(file("${local.athena_sql_dir}/ddl/mart_payment_mix.sql")),
      "$${gold_database}",
      var.gold_database_name,
    ),
    "$${data_lake_bucket}",
    var.data_lake_bucket_name,
  )
  mart_rate_code_mix_ddl_sql = replace(
    replace(
      trimspace(file("${local.athena_sql_dir}/ddl/mart_rate_code_mix.sql")),
      "$${gold_database}",
      var.gold_database_name,
    ),
    "$${data_lake_bucket}",
    var.data_lake_bucket_name,
  )
  mart_daily_kpi_insert_sql = replace(
    trimspace(file("${local.athena_sql_dir}/mart_daily_kpi.sql")),
    "$${gold_database}",
    var.gold_database_name,
  )
  mart_hourly_demand_insert_sql = replace(
    trimspace(file("${local.athena_sql_dir}/mart_hourly_demand.sql")),
    "$${gold_database}",
    var.gold_database_name,
  )
  mart_payment_mix_insert_sql = replace(
    trimspace(file("${local.athena_sql_dir}/mart_payment_mix.sql")),
    "$${gold_database}",
    var.gold_database_name,
  )
  mart_rate_code_mix_insert_sql = replace(
    trimspace(file("${local.athena_sql_dir}/mart_rate_code_mix.sql")),
    "$${gold_database}",
    var.gold_database_name,
  )
}

# trivy:ignore:AVD-AWS-0095 Operational alerts carry no PII; AWS-managed alias/aws/sns blocks CloudWatch Alarms and KMS CMK costs $1/mo (ADR 0002).
resource "aws_sns_topic" "etl_alerts" {
  name = local.sns_topic_name
}

resource "aws_sns_topic_subscription" "etl_alerts_email" {
  topic_arn = aws_sns_topic.etl_alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_cloudwatch_log_group" "taxi_etl" {
  name              = "/aws/vendedlogs/states/${local.state_machine_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_sfn_state_machine" "taxi_etl" {
  name     = local.state_machine_name
  type     = "STANDARD"
  role_arn = aws_iam_role.sfn_etl.arn

  definition = templatefile(local.asl_template_path, {
    silver_glue_job_name               = var.silver_glue_job_name
    gold_glue_job_name                 = var.gold_glue_job_name
    sns_topic_arn                      = aws_sns_topic.etl_alerts.arn
    athena_workgroup_name              = var.athena_workgroup_name
    gold_database_name                 = var.gold_database_name
    vw_trip_enriched_sql_json          = jsonencode(local.vw_trip_enriched_sql)
    mart_daily_kpi_ddl_sql_json        = jsonencode(local.mart_daily_kpi_ddl_sql)
    mart_hourly_demand_ddl_sql_json    = jsonencode(local.mart_hourly_demand_ddl_sql)
    mart_payment_mix_ddl_sql_json      = jsonencode(local.mart_payment_mix_ddl_sql)
    mart_rate_code_mix_ddl_sql_json    = jsonencode(local.mart_rate_code_mix_ddl_sql)
    mart_daily_kpi_insert_sql_json     = jsonencode(local.mart_daily_kpi_insert_sql)
    mart_hourly_demand_insert_sql_json = jsonencode(local.mart_hourly_demand_insert_sql)
    mart_payment_mix_insert_sql_json   = jsonencode(local.mart_payment_mix_insert_sql)
    mart_rate_code_mix_insert_sql_json = jsonencode(local.mart_rate_code_mix_insert_sql)
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.taxi_etl.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  depends_on = [
    aws_iam_role_policy.sfn_etl,
    aws_cloudwatch_log_group.taxi_etl,
  ]
}

resource "aws_cloudwatch_event_rule" "bronze_ingest" {
  name        = local.eventbridge_rule_name
  description = "Trigger taxi-etl Step Functions when Bronze TLC CSV/Parquet files land in S3."
  state       = var.enable_eventbridge_rule ? "ENABLED" : "DISABLED"

  event_pattern = jsonencode({
    source      = ["aws.s3"]
    detail-type = ["Object Created"]
    detail = {
      bucket = {
        name = [var.data_lake_bucket_name]
      }
      object = {
        key = [
          { wildcard = "bronze/yellow_tripdata/*.csv" },
          { wildcard = "bronze/yellow_tripdata/*.parquet" },
        ]
        size = [
          { numeric = [">", 0] },
        ]
      }
    }
  })
}

resource "aws_cloudwatch_event_target" "bronze_ingest_sfn" {
  rule      = aws_cloudwatch_event_rule.bronze_ingest.name
  target_id = "taxi-etl-state-machine"
  arn       = aws_sfn_state_machine.taxi_etl.arn
  role_arn  = aws_iam_role.eventbridge_sfn.arn

  input_transformer {
    input_paths = {
      bucket     = "$.detail.bucket.name"
      key        = "$.detail.object.key"
      size       = "$.detail.object.size"
      etag       = "$.detail.object.etag"
      event_time = "$.time"
    }

    input_template = <<EOT
{"bucket": "<bucket>", "key": "<key>", "size": <size>, "etag": "<etag>", "event_time": "<event_time>"}
EOT
  }

  retry_policy {
    maximum_event_age_in_seconds = 3600
    maximum_retry_attempts       = 3
  }
}
