-- Iceberg compaction (OPTIMIZE) and snapshot/orphan expiration (VACUUM) commands
-- Executed weekly via Step Functions (taxi-dev-iceberg-maintenance) on Athena taxi-dev-bi
-- or manually via: uv run --group etl python scripts/run_athena_marts.py --maintain

-- Silver layer
OPTIMIZE taxi_silver.trips_clean REWRITE DATA USING BIN_PACK;
VACUUM taxi_silver.trips_clean;

OPTIMIZE taxi_silver.trips_rejected REWRITE DATA USING BIN_PACK;
VACUUM taxi_silver.trips_rejected;

-- Gold fact & analytics marts
OPTIMIZE taxi_gold.fact_trips REWRITE DATA USING BIN_PACK;
VACUUM taxi_gold.fact_trips;

OPTIMIZE taxi_gold.mart_daily_kpi REWRITE DATA USING BIN_PACK;
VACUUM taxi_gold.mart_daily_kpi;

OPTIMIZE taxi_gold.mart_hourly_demand REWRITE DATA USING BIN_PACK;
VACUUM taxi_gold.mart_hourly_demand;

OPTIMIZE taxi_gold.mart_payment_mix REWRITE DATA USING BIN_PACK;
VACUUM taxi_gold.mart_payment_mix;

OPTIMIZE taxi_gold.mart_rate_code_mix REWRITE DATA USING BIN_PACK;
VACUUM taxi_gold.mart_rate_code_mix;
