# ADR 0003: Gold Star Schema v2

- **Status:** Accepted
- **Date:** 2026-12-15

## Context
The v1 Gold schema stored derived non-additive ratios (`fare_per_mile`, `tip_percentage`) and flags (`pickup_hour`, `is_rush_hour`, `year`, `month`) directly in `fact_trips`, lacked `dropoff_date_key`, `dim_time`, and `dim_location`, dropped `store_and_fwd_flag`, and had no unknown-member convention or static dimension seeds.

## Decision
Adopt **Star Schema v2** (formalized in [contracts/gold/star_schema_v2.yaml](../../../contracts/gold/star_schema_v2.yaml)):
1. **Grain:** 1 row = 1 deduplicated valid taxi trip, uniquely identified by a SHA-256 `trip_id` hash of `(vendor_id, pickup_datetime, dropoff_datetime, pickup_latitude, pickup_longitude, dropoff_latitude, dropoff_longitude, passenger_count, total_amount)`.
2. **Dimensions (6):**
   - `dim_date` (role-playing via `pickup_date_key` and `dropoff_date_key`),
   - `dim_time` (1,440 minute-of-day rows via `pickup_time_key`),
   - `dim_location` (~500m arithmetic lat/lon grid via `pickup_location_key` and `dropoff_location_key`, with nullable `zone`/`borough` for future TLC zone enrichment),
   - `dim_vendor`, `dim_payment_type`, `dim_rate_code` (loaded from static CSV seeds in `seeds/`).
3. **Unknown member convention:** Missing or unrecognized dimension codes map to `-1` (`Unknown`) so star joins never silently drop fact rows.
4. **Prohibited fact columns:** Remove `fare_per_mile`, `tip_percentage`, `is_rush_hour`, `pickup_hour`, `year`, and `month` from `fact_trips`. Compute ratios and weekday-only rush hour in Athena views and marts.
5. **Preserve ML columns & lineage:** Keep raw pickup/dropoff lat/lon, `store_and_fwd_flag`, and lineage columns (`batch_id`, `source_file`, `ingested_at`) on `fact_trips`.

## Consequences
- BI aggregations (`SUM(fare_amount) / SUM(trip_distance_miles)`, card-only tip percentage) cannot be corrupted by averaging pre-computed ratios.
- Contract tests in `tests/contracts/test_gold_contract.py` enforce FK integrity and prohibit non-additive columns from re-entering `fact_trips`.
