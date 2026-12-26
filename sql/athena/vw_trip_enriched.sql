CREATE OR REPLACE VIEW ${gold_database}.vw_trip_enriched AS
SELECT
  f.trip_id,
  date_format(f.pickup_datetime, '%Y-%m') AS year_month,
  f.pickup_datetime,
  f.dropoff_datetime,
  f.pickup_date_key,
  pd.full_date AS pickup_date,
  pd.year AS pickup_year,
  pd.quarter AS pickup_quarter,
  pd.month AS pickup_month,
  pd.month_name AS pickup_month_name,
  pd.day AS pickup_day,
  pd.day_of_week AS pickup_day_of_week,
  pd.day_name AS pickup_day_name,
  pd.is_weekend,
  pd.is_us_holiday,
  f.dropoff_date_key,
  dd.full_date AS dropoff_date,
  f.pickup_time_key,
  pt.hour_24 AS pickup_hour,
  pt.minute_of_hour AS pickup_minute,
  pt.time_of_day_bucket,
  pt.is_rush_hour_window,
  ((NOT pd.is_weekend) AND (NOT pd.is_us_holiday) AND pt.is_rush_hour_window) AS is_rush_hour,
  f.pickup_location_key,
  pl.grid_lat AS pickup_grid_lat,
  pl.grid_lon AS pickup_grid_lon,
  f.dropoff_location_key,
  dl.grid_lat AS dropoff_grid_lat,
  dl.grid_lon AS dropoff_grid_lon,
  f.vendor_key,
  v.vendor_name,
  f.payment_type_key,
  pmt.payment_name,
  f.rate_code_key,
  rc.rate_code_name,
  f.store_and_fwd_flag,
  f.passenger_count,
  f.trip_distance_miles,
  f.duration_minutes,
  f.fare_amount,
  f.extra_amount,
  f.mta_tax_amount,
  f.tip_amount,
  f.tolls_amount,
  f.improvement_surcharge,
  f.total_amount,
  CASE
    WHEN f.payment_type_key = 1 THEN COALESCE(f.tip_amount, 0.0)
    ELSE 0.0
  END AS card_tip_amount,
  CASE
    WHEN f.payment_type_key = 1 THEN f.fare_amount
    ELSE 0.0
  END AS card_fare_amount,
  CASE
    WHEN f.payment_type_key = 1 THEN 1
    ELSE 0
  END AS is_credit_card_trip
FROM ${gold_database}.fact_trips AS f
LEFT JOIN ${gold_database}.dim_date AS pd
  ON f.pickup_date_key = pd.date_key
LEFT JOIN ${gold_database}.dim_date AS dd
  ON f.dropoff_date_key = dd.date_key
LEFT JOIN ${gold_database}.dim_time AS pt
  ON f.pickup_time_key = pt.time_key
LEFT JOIN ${gold_database}.dim_location AS pl
  ON f.pickup_location_key = pl.location_key
LEFT JOIN ${gold_database}.dim_location AS dl
  ON f.dropoff_location_key = dl.location_key
LEFT JOIN ${gold_database}.dim_vendor AS v
  ON f.vendor_key = v.vendor_key
LEFT JOIN ${gold_database}.dim_payment_type AS pmt
  ON f.payment_type_key = pmt.payment_type_key
LEFT JOIN ${gold_database}.dim_rate_code AS rc
  ON f.rate_code_key = rc.rate_code_key
