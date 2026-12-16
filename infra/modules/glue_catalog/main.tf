resource "aws_glue_catalog_database" "silver" {
  name         = "taxi_silver"
  description  = "Validated, typed, and quarantined NYC taxi trips (Iceberg)."
  location_uri = "s3://${var.data_lake_bucket_name}/silver/"
}

resource "aws_glue_catalog_database" "gold" {
  name         = "taxi_gold"
  description  = "Star schema v2 and analytics marts for NYC taxi trips (Iceberg)."
  location_uri = "s3://${var.data_lake_bucket_name}/gold/"
}
