CREATE TABLE IF NOT EXISTS ${gold_database}.mart_hourly_demand (
  year_month string,
  pickup_day_of_week int,
  pickup_day_name string,
  is_weekend boolean,
  pickup_hour int,
  time_of_day_bucket string,
  is_rush_hour boolean,
  pickup_location_key bigint,
  pickup_grid_lat double,
  pickup_grid_lon double,
  trip_count bigint,
  total_passengers bigint,
  total_distance_miles double,
  total_duration_minutes double,
  total_fare_amount double,
  total_revenue_amount double,
  card_tip_amount double,
  card_fare_amount double,
  fare_per_mile double,
  card_tip_percentage double
)
PARTITIONED BY (year_month)
LOCATION 's3://${data_lake_bucket}/gold/marts/mart_hourly_demand/'
TBLPROPERTIES (
  'table_type'='ICEBERG',
  'format'='parquet',
  'write_compression'='snappy',
  'vacuum_min_snapshots_to_keep'='3',
  'vacuum_max_snapshot_age_seconds'='259200'
)
