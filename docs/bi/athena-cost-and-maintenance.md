# Athena Query Cost Benchmarks & Iceberg Maintenance

Measured cost and performance benchmarks for the `taxi-dev-bi` Athena Engine v3 workgroup (enforced **10 GiB** per-query scan limit, SSE-S3 results under `s3://taxi-dev-lake-472125991652/athena-results/`, pricing **$5.00 / TiB** scanned).

## 1. Live Mart Build & Reconciliation Benchmarks (46.1M Trips)

Run via `scripts/run_athena_marts.py` on `2026-12-26` across `2015-01`, `2016-01`, `2016-02`, and `2016-03`:

| Operation | Output Rows | Data Scanned (MiB) | Engine Time (s) | Est. Cost (USD) |
|---|---:|---:|---:|---:|
| Bootstrap (`vw_trip_enriched` + 4 Iceberg DDLs) | — | 0.00 | 0.29–0.64 each | $0.000000 |
| Single-month `DELETE` (per mart) | — | 0.00 | 0.44–1.86 | $0.000000 |
| Single-month `INSERT INTO mart_daily_kpi` | 122 total | 175.55–203.90 | 7.87–8.49 | $0.000837–$0.000972 |
| Single-month `INSERT INTO mart_hourly_demand` | 416,527 total | 174.57–202.88 | 8.36–9.57 | $0.000832–$0.000967 |
| Single-month `INSERT INTO mart_payment_mix` | 34 total | 174.54–202.85 | 7.06–8.36 | $0.000832–$0.000967 |
| Single-month `INSERT INTO mart_rate_code_mix` | 56 total | 175.55–203.90 | 6.67–8.90 | $0.000837–$0.000972 |
| Full 4-month bootstrap + build + reconcile (42 queries) | — | **3,329.54** | — | **$0.015876** |
| Idempotent 1-month refresh (`2016-02`) + reconcile (13 queries) | — | **1,030.16** | — | **$0.004912** |
| Reconcile `fact_trips` (all 4 months) | 4 | 297.72 | 2.16–2.95 | $0.001420 |
| Reconcile `mart_hourly_demand` (all 4 months) | 4 | 2.44 | 0.94–2.67 | $0.000012 |
| Reconcile `mart_daily_kpi` / `payment_mix` / `rate_code_mix` | 4 each | 0.00 | 0.66–2.38 | $0.000000 |

**Reconciliation parity (all 4 marts vs `fact_trips`):**
- `2015-01`: `12,413,563` rows, `$186,889,682.40` (diff = `0` rows, `$0.00`)
- `2016-01`: `10,656,564` rows, `$165,750,719.15` (diff = `0` rows, `$0.00`)
- `2016-02`: `11,122,203` rows, `$172,334,616.06` (diff = `0` rows, `$0.00`)
- `2016-03`: `11,939,328` rows, `$190,109,298.54` (diff = `0` rows, `$0.00`)

**End-to-end Step Functions verification (`taxi-dev-etl`):**
- Execution `phase5-e2e-2016-02-002` on `2026-12-28` (`11:32:16` → `11:52:54` +07:00, **20m38s** wall time, **SUCCEEDED**): ran `BronzeToSilver` → `DataQualityGate` → `SilverToGold` → `EnsureTripEnrichedView` → `PrepareMartParams` → 4 parallel `BuildMarts` branches (`Ensure*` → `Delete*` → `Insert*`) → `NotifySuccess`, followed by `run_athena_marts.py --reconcile` confirming `11,122,203` rows and `$172,334,616.06` for `2016-02` (`diff = 0`, `$0.00`; 5 reconcile queries, `300.15 MiB`, est. `$0.001431`).

## 2. Why Partition Pruning Matters

`fact_trips` is partitioned by `months(pickup_datetime)` (~2.99 GB total across 16 Zstd Parquet files; `pickup_datetime` is `timestamp(6) with time zone` in Athena Engine v3).

- **Do:** Filter with an explicit UTC range predicate on the raw column:
  ```sql
  WHERE pickup_datetime >= CAST(date_parse(?, '%Y-%m-%d') AS TIMESTAMP) AT TIME ZONE 'UTC'
    AND pickup_datetime < date_add('month', 1, CAST(date_parse(?, '%Y-%m-%d') AS TIMESTAMP) AT TIME ZONE 'UTC')
  ```
  Each monthly mart insert scans only **~175–204 MiB** instead of the full table.
- **Avoid:** Wrapping `pickup_datetime` in `date_format(pickup_datetime, '%Y-%m') = ...` inside `WHERE`, which defeats Iceberg hidden-partition pruning.

## 3. Iceberg Maintenance Strategy

### Decision: Weekly Athena `OPTIMIZE` + `VACUUM` via Step Functions
Instead of enabling AWS Glue Automatic Table Optimization (always-on DPU charges per managed optimizer run, which risks exceeding the **$10/month** dev budget), maintenance runs **weekly on Sundays at 03:00 UTC** via EventBridge → Step Functions `taxi-dev-iceberg-maintenance`:

1. **Sequential execution (`MaxConcurrency = 1`)** over the 7 Silver/Gold Iceberg tables (`trips_clean`, `trips_rejected`, `fact_trips`, and the 4 `mart_*` tables).
2. **`OPTIMIZE <table> REWRITE DATA USING BIN_PACK`** compacts small files produced by incremental `INSERT`/`DELETE` cycles.
3. **`VACUUM <table>`** expires old snapshots and removes unreferenced orphan files.
4. **Snapshot retention properties** on every Athena-created mart table:
   - `vacuum_min_snapshots_to_keep = '3'`
   - `vacuum_max_snapshot_age_seconds = '259200'` (3 days)

S3 versioning lifecycle rules (`silver/` and `gold/` noncurrent expiry = `7 days`) ensure compacted/vacuumed files are permanently cleaned up without storage bloat.

### Measured Maintenance Run (`taxi-dev-iceberg-maintenance`)

Execution `maint-phase5-verify-001` on `2026-12-26` (`21:53:09` → `22:07:32` +07:00, **14m23s** wall time due to Step Functions `.sync` polling cadence, **SUCCEEDED**):

| Table | `OPTIMIZE` Scanned (MiB) | `OPTIMIZE` Engine (s) | `VACUUM` Scanned (MiB) | `VACUUM` Engine (s) |
|---|---:|---:|---:|---:|
| `taxi_silver.trips_clean` | 194.59 | 23.13 | 0.00 | 2.21 |
| `taxi_silver.trips_rejected` | 20.51 | 4.41 | 0.00 | 1.97 |
| `taxi_gold.fact_trips` | 0.00 | 0.77 | 0.00 | 1.77 |
| `taxi_gold.mart_daily_kpi` | 0.02 | 3.66 | 0.00 | 2.37 |
| `taxi_gold.mart_hourly_demand` | 17.79 | 3.04 | 0.00 | 2.19 |
| `taxi_gold.mart_payment_mix` | 0.00 | 0.76 | 0.00 | 2.13 |
| `taxi_gold.mart_rate_code_mix` | 0.01 | 1.94 | 0.00 | 1.95 |
| **Total** | **232.92** | **37.71** | **0.00** | **14.59** |

Estimated weekly maintenance cost: **$0.001111** (~$0.005/month).
