WITH base_binned AS (
  SELECT
    year_month,
    CASE
      WHEN fare_amount < 5.0 THEN '01_lt_5'
      WHEN fare_amount < 7.0 THEN '02_5_7'
      WHEN fare_amount < 9.0 THEN '03_7_9'
      WHEN fare_amount < 11.5 THEN '04_9_11.5'
      WHEN fare_amount < 14.5 THEN '05_11.5_14.5'
      WHEN fare_amount < 18.5 THEN '06_14.5_18.5'
      WHEN fare_amount < 25.0 THEN '07_18.5_25'
      WHEN fare_amount < 40.0 THEN '08_25_40'
      WHEN fare_amount < 52.0 THEN '09_40_52'
      ELSE '10_ge_52'
    END AS fare_bin,
    CASE
      WHEN trip_distance_miles < 0.7 THEN '01_lt_0.7'
      WHEN trip_distance_miles < 1.1 THEN '02_0.7_1.1'
      WHEN trip_distance_miles < 1.6 THEN '03_1.1_1.6'
      WHEN trip_distance_miles < 2.2 THEN '04_1.6_2.2'
      WHEN trip_distance_miles < 3.0 THEN '05_2.2_3.0'
      WHEN trip_distance_miles < 4.5 THEN '06_3.0_4.5'
      WHEN trip_distance_miles < 7.0 THEN '07_4.5_7.0'
      WHEN trip_distance_miles < 12.0 THEN '08_7.0_12.0'
      WHEN trip_distance_miles < 20.0 THEN '09_12.0_20.0'
      ELSE '10_ge_20.0'
    END AS dist_bin,
    CASE
      WHEN duration_minutes < 4.0 THEN '01_lt_4'
      WHEN duration_minutes < 6.0 THEN '02_4_6'
      WHEN duration_minutes < 8.0 THEN '03_6_8'
      WHEN duration_minutes < 10.5 THEN '04_8_10.5'
      WHEN duration_minutes < 13.0 THEN '05_10.5_13'
      WHEN duration_minutes < 16.5 THEN '06_13_16.5'
      WHEN duration_minutes < 21.0 THEN '07_16.5_21'
      WHEN duration_minutes < 28.0 THEN '08_21_28'
      WHEN duration_minutes < 40.0 THEN '09_28_40'
      ELSE '10_ge_40'
    END AS dur_bin,
    CASE
      WHEN haversine_dist < 0.5 THEN '01_lt_0.5'
      WHEN haversine_dist < 0.85 THEN '02_0.5_0.85'
      WHEN haversine_dist < 1.25 THEN '03_0.85_1.25'
      WHEN haversine_dist < 1.75 THEN '04_1.25_1.75'
      WHEN haversine_dist < 2.4 THEN '05_1.75_2.4'
      WHEN haversine_dist < 3.5 THEN '06_2.4_3.5'
      WHEN haversine_dist < 5.5 THEN '07_3.5_5.5'
      WHEN haversine_dist < 9.0 THEN '08_5.5_9.0'
      WHEN haversine_dist < 14.0 THEN '09_9.0_14.0'
      ELSE '10_ge_14.0'
    END AS hav_bin,
    CASE
      WHEN detour_ratio < 1.0 THEN '01_lt_1.0'
      WHEN detour_ratio < 1.1 THEN '02_1.0_1.1'
      WHEN detour_ratio < 1.18 THEN '03_1.1_1.18'
      WHEN detour_ratio < 1.25 THEN '04_1.18_1.25'
      WHEN detour_ratio < 1.33 THEN '05_1.25_1.33'
      WHEN detour_ratio < 1.42 THEN '06_1.33_1.42'
      WHEN detour_ratio < 1.55 THEN '07_1.42_1.55'
      WHEN detour_ratio < 1.75 THEN '08_1.55_1.75'
      WHEN detour_ratio < 2.1 THEN '09_1.75_2.1'
      ELSE '10_ge_2.1'
    END AS detour_bin,
    CASE
      WHEN pickup_hour < 6 THEN '01_00_05'
      WHEN pickup_hour < 8 THEN '02_06_07'
      WHEN pickup_hour < 10 THEN '03_08_09'
      WHEN pickup_hour < 12 THEN '04_10_11'
      WHEN pickup_hour < 14 THEN '05_12_13'
      WHEN pickup_hour < 16 THEN '06_14_15'
      WHEN pickup_hour < 18 THEN '07_16_17'
      WHEN pickup_hour < 20 THEN '08_18_19'
      WHEN pickup_hour < 22 THEN '09_20_21'
      ELSE '10_22_23'
    END AS hour_bin,
    COALESCE(rate_code_name, 'Unknown') AS rate_code_name,
    COALESCE(vendor_name, 'Unknown') AS vendor_name,
    COALESCE(distance_bucket, 'Unknown') AS distance_bucket
  FROM ${gold_database}.mart_ml_trip_features
  WHERE is_clean_train_eligible = 1
),
unpivoted AS (
  SELECT
    b.year_month,
    u.feature_name,
    u.feature_type,
    u.bucket_label
  FROM base_binned b
  CROSS JOIN UNNEST(
    ARRAY[
      'fare_amount',
      'trip_distance_miles',
      'duration_minutes',
      'haversine_dist',
      'detour_ratio',
      'pickup_hour',
      'rate_code_name',
      'vendor_name',
      'distance_bucket'
    ],
    ARRAY[
      'numeric',
      'numeric',
      'numeric',
      'numeric',
      'numeric',
      'numeric',
      'categorical',
      'categorical',
      'categorical'
    ],
    ARRAY[
      b.fare_bin,
      b.dist_bin,
      b.dur_bin,
      b.hav_bin,
      b.detour_bin,
      b.hour_bin,
      b.rate_code_name,
      b.vendor_name,
      b.distance_bucket
    ]
  ) AS u(feature_name, feature_type, bucket_label)
),
bin_counts AS (
  SELECT
    year_month,
    feature_name,
    feature_type,
    bucket_label,
    COUNT(*) AS cnt
  FROM unpivoted
  GROUP BY 1, 2, 3, 4
),
month_totals AS (
  SELECT
    year_month,
    feature_name,
    SUM(cnt) AS month_rows
  FROM bin_counts
  GROUP BY 1, 2
),
all_months AS (
  SELECT DISTINCT year_month FROM month_totals
),
all_buckets AS (
  SELECT DISTINCT feature_name, feature_type, bucket_label FROM bin_counts
),
dense_props AS (
  SELECT
    m.year_month,
    b.feature_name,
    b.feature_type,
    b.bucket_label,
    COALESCE(c.cnt, 0) AS cnt,
    mt.month_rows,
    GREATEST(CAST(COALESCE(c.cnt, 0) AS DOUBLE) / NULLIF(CAST(mt.month_rows AS DOUBLE), 0.0), 1e-6) AS prop
  FROM all_months m
  CROSS JOIN all_buckets b
  JOIN month_totals mt
    ON mt.year_month = m.year_month
   AND mt.feature_name = b.feature_name
  LEFT JOIN bin_counts c
    ON c.year_month = m.year_month
   AND c.feature_name = b.feature_name
   AND c.bucket_label = b.bucket_label
),
baseline_props AS (
  SELECT
    feature_name,
    feature_type,
    bucket_label,
    prop AS base_prop,
    month_rows AS baseline_rows
  FROM dense_props
  WHERE year_month = '${baseline_month}'
),
psi_agg AS (
  SELECT
    '${baseline_month}' AS baseline_month,
    d.year_month,
    d.feature_name,
    d.feature_type,
    MAX(b.baseline_rows) AS baseline_rows,
    MAX(d.month_rows) AS current_rows,
    ROUND(SUM((d.prop - b.base_prop) * LN(d.prop / b.base_prop)), 6) AS psi_value
  FROM dense_props d
  JOIN baseline_props b
    ON b.feature_name = d.feature_name
   AND b.bucket_label = d.bucket_label
  GROUP BY 1, 2, 3, 4
)
SELECT
  baseline_month,
  year_month,
  feature_name,
  feature_type,
  baseline_rows,
  current_rows,
  psi_value,
  CASE
    WHEN psi_value < 0.10 THEN 'stable'
    WHEN psi_value < 0.25 THEN 'moderate_drift'
    ELSE 'significant_drift'
  END AS drift_status
FROM psi_agg
ORDER BY year_month, psi_value DESC, feature_name
