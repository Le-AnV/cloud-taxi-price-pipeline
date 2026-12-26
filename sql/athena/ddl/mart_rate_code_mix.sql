CREATE TABLE IF NOT EXISTS ${gold_database}.mart_rate_code_mix (
  year_month string,
  rate_code_key int,
  rate_code_name string,
  is_rush_hour boolean,
  trip_count bigint,
  total_passengers bigint,
  total_distance_miles double,
  total_duration_minutes double,
  total_fare_amount double,
  total_tip_amount double,
  total_tolls_amount double,
  total_revenue_amount double,
  card_tip_amount double,
  card_fare_amount double,
  fare_per_mile double,
  card_tip_percentage double
)
PARTITIONED BY (year_month)
LOCATION 's3://${data_lake_bucket}/gold/marts/mart_rate_code_mix/'
TBLPROPERTIES (
  'table_type'='ICEBERG',
  'format'='parquet',
  'write_compression'='snappy',
  'vacuum_min_snapshots_to_keep'='3',
  'vacuum_max_snapshot_age_seconds'='259200'
)
