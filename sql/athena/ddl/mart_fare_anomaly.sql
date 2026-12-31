CREATE TABLE IF NOT EXISTS ${gold_database}.mart_fare_anomaly (
  trip_id string,
  pickup_datetime timestamp,
  year_month string,
  pickup_hour int,
  weekday string,
  vendor_name string,
  rate_code_name string,
  distance_bucket string,
  pickup_latitude double,
  pickup_longitude double,
  dropoff_latitude double,
  dropoff_longitude double,
  trip_distance_miles double,
  duration_minutes double,
  fare_amount double,
  predicted_fare_amount double,
  fare_residual double,
  abs_fare_residual double,
  residual_zscore double,
  isolation_score double,
  is_residual_anomaly boolean,
  is_iforest_anomaly boolean,
  anomaly_type string,
  severity string,
  scored_at timestamp
)
PARTITIONED BY (year_month)
LOCATION 's3://${data_lake_bucket}/gold/marts/mart_fare_anomaly/'
TBLPROPERTIES (
  'table_type'='ICEBERG',
  'format'='parquet',
  'write_compression'='snappy',
  'vacuum_min_snapshots_to_keep'='3',
  'vacuum_max_snapshot_age_seconds'='259200'
)
