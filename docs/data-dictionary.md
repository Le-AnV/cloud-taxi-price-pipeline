# Data Dictionary

Human-readable catalog for the NYC Yellow Taxi Medallion Lakehouse. Machine-enforced specifications live under [contracts/](../contracts/README.md) and are validated on every PR by `uv run pytest -m contract`.

## Source Scope

- **Dataset:** [Kaggle — NYC Yellow Taxi Trip Data (Elemento)](https://www.kaggle.com/datasets/elemento/nyc-yellow-taxi-trip-data) (upstream: [NYC TLC Trip Record Data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page))
- **Target files (4):** `2015-01`, `2016-01`, `2016-02`, `2016-03` (`47,248,845` raw Bronze rows / `6.9 GiB` → `46,131,658` clean Silver & Gold trips; `1,117,187` [`2.36%`] quarantined in Silver; all contain pickup/dropoff latitude and longitude)
- **Bronze S3 path contract:** `bronze/yellow_tripdata/year=YYYY/month=MM/yellow_tripdata_YYYY-MM.csv`

---

## 1. Bronze Layer (`contracts/bronze/yellow_tripdata_v1.yaml`)

Raw UTF-8 CSV files with header row (19 columns), stored immutably in S3:

| Raw Column | Expected Raw Type | Silver Target Column |
|---|---|---|
| `VendorID` | `string` (int) | `vendor_id` |
| `tpep_pickup_datetime` | `string` (timestamp) | `pickup_datetime` |
| `tpep_dropoff_datetime` | `string` (timestamp) | `dropoff_datetime` |
| `passenger_count` | `string` (int) | `passenger_count` |
| `trip_distance` | `string` (double) | `trip_distance_miles` |
| `pickup_longitude` | `string` (double) | `pickup_longitude` |
| `pickup_latitude` | `string` (double) | `pickup_latitude` |
| `RateCodeID` | `string` (int) | `rate_code_id` |
| `store_and_fwd_flag` | `string` | `store_and_fwd_flag` |
| `dropoff_longitude` | `string` (double) | `dropoff_longitude` |
| `dropoff_latitude` | `string` (double) | `dropoff_latitude` |
| `payment_type` | `string` (int) | `payment_type` |
| `fare_amount` | `string` (double) | `fare_amount` |
| `extra` | `string` (double) | `extra_amount` |
| `mta_tax` | `string` (double) | `mta_tax_amount` |
| `tip_amount` | `string` (double) | `tip_amount` |
| `tolls_amount` | `string` (double) | `tolls_amount` |
| `improvement_surcharge` | `string` (double) | `improvement_surcharge` |
| `total_amount` | `string` (double) | `total_amount` |

---

## 2. Silver Layer (`taxi_silver`, Apache Iceberg)

Defined in [contracts/silver/trips_v1.yaml](../contracts/silver/trips_v1.yaml).

### Tables
- **`taxi_silver.trips_clean`**: Validated, typed, deduplicated trips partitioned by `months(pickup_datetime)`. Contains the 19 standardized columns above plus 3 lineage columns: `batch_id` (`string`), `source_file` (`string`), and `ingested_at` (`timestamp`).
- **`taxi_silver.trips_rejected`**: Quarantined rows that fail any validity or deduplication rule, partitioned by `days(ingested_at)`. Includes all Silver columns plus `reject_reason` (`string`, non-null).

### Validity Rules & Data Quality Invariants
- **Conservation invariant:** `rows_in == rows_clean + rows_rejected` per batch.
- **Quality gate:** `rejected_ratio <= 0.05` (5% max rejected threshold for automated Step Functions gating).
- **Domain bounds:**
  - NYC coordinates: `latitude` in `[40.5, 41.0]`, `longitude` in `[-74.5, -72.5]` (both pickup and dropoff).
  - `dropoff_datetime > pickup_datetime`, duration in `(0, 360]` minutes.
  - `passenger_count` in `[1, 6]`.
  - `fare_amount` in `(0, 500]`, `trip_distance_miles` in `(0, 200]`.
- **Standardized `reject_reason` values:** `MISSING_REQUIRED_FIELD`, `INVALID_TIMESTAMP_ORDER`, `OUT_OF_NYC_BOUNDS`, `INVALID_PASSENGER_COUNT`, `INVALID_FARE_AMOUNT`, `INVALID_TRIP_DISTANCE`, `INVALID_DURATION`, `DUPLICATE_TRIP`.

---

## 3. Gold Layer — Star Schema v2 (`taxi_gold`, Apache Iceberg)

Defined in [contracts/gold/star_schema_v2.yaml](../contracts/gold/star_schema_v2.yaml).

- **Grain:** *1 row = 1 deduplicated valid taxi trip.*
- **Unknown member convention:** Every dimension includes a `-1` (`Unknown`) sentinel row. Unmapped or null dimension keys in `fact_trips` default to `-1` rather than being dropped.

### Fact Table: `taxi_gold.fact_trips`
- **Primary key:** `trip_id` — SHA-256 hex digest of `(vendor_id, pickup_datetime, dropoff_datetime, pickup_latitude, pickup_longitude, dropoff_latitude, dropoff_longitude, passenger_count, total_amount)`.
- **Partitioning:** `months(pickup_datetime)` (idempotent `MERGE INTO` on `trip_id`).
- **Foreign keys (8):**
  - Role-playing dates: `pickup_date_key`, `dropoff_date_key` → `dim_date.date_key`
  - Time of day: `pickup_time_key` → `dim_time.time_key`
  - Role-playing locations: `pickup_location_key`, `dropoff_location_key` → `dim_location.location_key`
  - Static dimensions: `vendor_key` → `dim_vendor.vendor_key`, `payment_type_key` → `dim_payment_type.payment_type_key`, `rate_code_key` → `dim_rate_code.rate_code_key`
- **Attributes & measures:** `store_and_fwd_flag`, `pickup_datetime`, `dropoff_datetime`, `passenger_count`, `trip_distance_miles`, `duration_minutes`, `fare_amount`, `extra_amount`, `mta_tax_amount`, `tip_amount`, `tolls_amount`, `improvement_surcharge`, `total_amount`, raw `pickup_latitude`/`pickup_longitude`/`dropoff_latitude`/`dropoff_longitude` (preserved for ML), and lineage (`batch_id`, `source_file`, `ingested_at`).
- **Prohibited columns in `fact_trips`:** `fare_per_mile`, `tip_percentage`, `is_rush_hour`, `pickup_hour`, `year`, `month` (enforced by CI contract tests).

### Dimension Tables (6)

| Table | Primary Key | Grain / Population | Key Attributes |
|---|---|---|---|
| `dim_date` | `date_key` (`YYYYMMDD` int, `-1` unknown) | Pre-generated calendar (`2014-01-01..2017-12-31`, 1,462 rows incl. `-1`) | `full_date`, `year`, `quarter`, `month`, `month_name`, `day`, `day_of_week` (ISO 1=Mon..7=Sun), `day_name`, `is_weekend`, `is_us_holiday` (10 US federal holidays, actual & OPM observed) |
| `dim_time` | `time_key` (`HHMM` int, `-1` unknown) | 1,440 minutes of day + `-1` (1,441 rows) | `hour_24`, `minute_of_hour`, `time_of_day_bucket` (`Night`, `Morning`, `Afternoon`, `Evening`, `Unknown`), `is_rush_hour_window` (`07–09`, `16–19`) |
| `dim_location` | `location_key` (`bigint`, `-1` unknown) | ~500m arithmetic lat/lon grid (`lat_step=0.0045°`, `lon_step=0.0060°`, `stride=10000`) | `grid_lat`, `grid_lon`, `zone_name` (nullable), `borough` (nullable) |
| `dim_vendor` | `vendor_key` (`int`) | Static seed ([seeds/dim_vendor.csv](../seeds/dim_vendor.csv)) | `vendor_name` (`-1: Unknown`, `1: Creative Mobile Technologies`, `2: VeriFone Inc`) |
| `dim_payment_type` | `payment_type_key` (`int`) | Static seed ([seeds/dim_payment_type.csv](../seeds/dim_payment_type.csv)) | `payment_name` (`-1: Unknown`, `1: Credit Card`, `2: Cash`, `3: No Charge`, `4: Dispute`, `5: Unknown`, `6: Voided Trip`) |
| `dim_rate_code` | `rate_code_key` (`int`) | Static seed ([seeds/dim_rate_code.csv](../seeds/dim_rate_code.csv)) | `rate_code_name` (`-1: Unknown`, `1: Standard Rate`, `2: JFK`, `3: Newark`, `4: Nassau or Westchester`, `5: Negotiated Fare`, `6: Group Ride`) |

---

## 4. Canonical BI Metric Definitions

All Athena views, marts, and Power BI measures MUST compute non-additive ratios from aggregated sums rather than averaging row-level ratios:

- **Fare per Mile (USD/mi):**
  ```sql
  SUM(fare_amount) / NULLIF(SUM(trip_distance_miles), 0)
  ```
- **Credit Card Tip Percentage (%):** *(cash tips are not recorded in TLC meters, so card-only is canonical)*
  ```sql
  100.0 * SUM(CASE WHEN payment_type_key = 1 THEN tip_amount ELSE 0 END)
        / NULLIF(SUM(CASE WHEN payment_type_key = 1 THEN fare_amount ELSE 0 END), 0)
  ```
- **Weekday Rush Hour (`is_rush_hour`):**
  Evaluated in `vw_trip_enriched` / marts by joining `dim_date` and `dim_time`:
  ```sql
  (NOT d.is_weekend) AND (NOT d.is_us_holiday) AND t.is_rush_hour_window
  ```
  where `is_rush_hour_window` covers hours `07:00–09:59` and `16:00–19:59`.

---

## 5. ML Feature Mart (`taxi_gold.mart_ml_trip_features`, Apache Iceberg)

Produced by `src/taxi_ml/prepare.py` (AWS Glue 5.0 job `taxi-dev-ml-prepare`) conforming to [contracts/ml/fare_features_v3.yaml](../contracts/ml/fare_features_v3.yaml):

- **Grain:** *1 row = 1 Tier-1 valid taxi trip* (excludes voided/dispute/no-charge/unknown payment types, unknown rate codes, `fare_amount < $2.50`, distance outside `[0.05, 60]` mi, and out-of-NYC coordinates).
- **Partitioning:** `year_month` (`2015-01`, `2016-01`, `2016-02`, `2016-03`), Iceberg v2 with `zstd` compression.
- **Metadata & target columns:** `trip_id`, `pickup_datetime`, `year_month`, `split`, `distance_bucket` (`lt_1mi`, `1_3mi`, `3_10mi`, `gt_10mi`), `is_metered_or_flat_rate` (`0` for `Negotiated Fare`, `1` otherwise), `is_clean_train_eligible` (Tier-2 physical consistency flag: `trip_distance >= 0.85 * haversine`, speed in `[1, 75]` mph, `fare <= $250`, standard-rate meter sanity), `fare_amount`, `duration_minutes` (ETA target; prohibited as an input feature).
- **Feature columns (31):** Exact ordered columns of `taxi_features.ALL_FEATURE_COLUMNS` (zero post-trip leakage).
- **Strict temporal split:**
  - `train`: `2015-01`, `2016-01`, and `2016-02-01..2016-02-14` (`is_clean_train_eligible = 1`)
  - `val`: `2016-02-15..2016-02-29` (`is_clean_train_eligible = 1`)
  - `test`: `2016-03-01..2016-03-31` (exported as both `test_clean` and full Tier-1 `test_full_valid`)

---

## 6. Fare Anomaly Mart (`taxi_gold.mart_fare_anomaly`, Apache Iceberg)

Produced by `src/taxi_ml/anomaly.py` (mode `anomaly` / `extensions`) and loaded into Iceberg via `scripts/run_fare_anomaly_mart.py` (`sql/athena/ddl/mart_fare_anomaly.sql`).

- **Grain:** *1 row = 1 flagged anomalous taxi trip* (`32,008` flagged across `1,500,000` scored trips — `2.13%`).
- **Partitioning:** `year_month` (stored under `s3://<bucket>/gold/marts/mart_fare_anomaly/`).
- **Detection methods:** per-rate-code robust residual z-score (`|z| >= 3.5` and `|residual| >= $5.00`) plus multivariate `IsolationForest` (`contamination = 0.01`).
- **Key columns:** `trip_id`, `pickup_datetime`, `year_month`, `pickup_hour`, `weekday`, `vendor_name`, `rate_code_name`, `distance_bucket`, `pickup_latitude`, `pickup_longitude`, `dropoff_latitude`, `dropoff_longitude`, `trip_distance_miles`, `duration_minutes`, `fare_amount`, `predicted_fare_amount`, `fare_residual`, `abs_fare_residual`, `residual_zscore`, `isolation_score`, `is_residual_anomaly`, `is_iforest_anomaly`, `anomaly_type`, `severity`, `scored_at`.
