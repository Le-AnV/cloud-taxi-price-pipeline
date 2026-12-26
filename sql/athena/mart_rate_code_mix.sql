INSERT INTO ${gold_database}.mart_rate_code_mix (
  year_month,
  rate_code_key,
  rate_code_name,
  is_rush_hour,
  trip_count,
  total_passengers,
  total_distance_miles,
  total_duration_minutes,
  total_fare_amount,
  total_tip_amount,
  total_tolls_amount,
  total_revenue_amount,
  card_tip_amount,
  card_fare_amount,
  fare_per_mile,
  card_tip_percentage
)
SELECT
  year_month,
  rate_code_key,
  rate_code_name,
  is_rush_hour,
  COUNT(*) AS trip_count,
  SUM(CAST(passenger_count AS bigint)) AS total_passengers,
  SUM(trip_distance_miles) AS total_distance_miles,
  SUM(duration_minutes) AS total_duration_minutes,
  SUM(fare_amount) AS total_fare_amount,
  SUM(COALESCE(tip_amount, 0.0)) AS total_tip_amount,
  SUM(COALESCE(tolls_amount, 0.0)) AS total_tolls_amount,
  SUM(total_amount) AS total_revenue_amount,
  SUM(card_tip_amount) AS card_tip_amount,
  SUM(card_fare_amount) AS card_fare_amount,
  SUM(fare_amount) / NULLIF(SUM(trip_distance_miles), 0.0) AS fare_per_mile,
  100.0 * SUM(card_tip_amount) / NULLIF(SUM(card_fare_amount), 0.0) AS card_tip_percentage
FROM ${gold_database}.vw_trip_enriched
WHERE pickup_datetime >= CAST(date_parse(?, '%Y-%m-%d') AS TIMESTAMP) AT TIME ZONE 'UTC'
  AND pickup_datetime < date_add('month', 1, CAST(date_parse(?, '%Y-%m-%d') AS TIMESTAMP) AT TIME ZONE 'UTC')
GROUP BY
  year_month,
  rate_code_key,
  rate_code_name,
  is_rush_hour
