CREATE TABLE IF NOT EXISTS ${gold_database}.mart_daily_kpi (
  year_month string,
  pickup_date_key int,
  pickup_date date,
  pickup_year int,
  pickup_quarter int,
  pickup_month int,
  pickup_day_of_week int,
  pickup_day_name string,
  is_weekend boolean,
  is_us_holiday boolean,
  trip_count bigint,
  rush_hour_trip_count bigint,
  credit_card_trip_count bigint,
  total_passengers bigint,
  total_distance_miles double,
  total_duration_minutes double,
  total_fare_amount double,
  total_tip_amount double,
  total_tolls_amount double,
  total_revenue_amount double,
  card_tip_amount double,
  card_fare_amount double,
  avg_fare_per_trip double,
  avg_distance_miles double,
  avg_duration_minutes double,
  fare_per_mile double,
  card_tip_percentage double
)
PARTITIONED BY (year_month)
LOCATION 's3://${data_lake_bucket}/gold/marts/mart_daily_kpi/'
TBLPROPERTIES (
  'table_type'='ICEBERG',
  'format'='parquet',
  'write_compression'='snappy',
  'vacuum_min_snapshots_to_keep'='3',
  'vacuum_max_snapshot_age_seconds'='259200'
)
