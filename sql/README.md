# Analytics SQL (Athena & Marts)

Versioned Amazon Athena Engine v3 DDL and DML for analytics views and Apache Iceberg data marts (**Phase 5**). All queries follow the canonical metric definitions in [docs/data-dictionary.md](../docs/data-dictionary.md) (weekday-only `is_rush_hour`, additive-safe `SUM(fare)/SUM(distance)`, and credit-card-only `tip_percentage`).

## File Inventory

| Path | Purpose |
|---|---|
| `sql/athena/vw_trip_enriched.sql` | Star-join view of `taxi_gold.fact_trips` + all 6 Star Schema v2 dimensions (excludes row-level non-additive ratios) |
| `sql/athena/ddl/mart_daily_kpi.sql` | Iceberg DDL for daily KPI summary (`year_month` partitioned) |
| `sql/athena/ddl/mart_hourly_demand.sql` | Iceberg DDL for `day_of_week × hour × is_rush_hour × grid` demand (`year_month` partitioned) |
| `sql/athena/ddl/mart_payment_mix.sql` | Iceberg DDL for payment type × rush-hour mix (`year_month` partitioned) |
| `sql/athena/ddl/mart_rate_code_mix.sql` | Iceberg DDL for rate code × rush-hour mix (`year_month` partitioned) |
| `sql/athena/mart_daily_kpi.sql` | Parameterized monthly `INSERT INTO` refresh with partition-pruning `pickup_datetime` range filter |
| `sql/athena/mart_hourly_demand.sql` | Parameterized monthly `INSERT INTO` refresh with partition-pruning `pickup_datetime` range filter |
| `sql/athena/mart_payment_mix.sql` | Parameterized monthly `INSERT INTO` refresh with partition-pruning `pickup_datetime` range filter |
| `sql/athena/mart_rate_code_mix.sql` | Parameterized monthly `INSERT INTO` refresh with partition-pruning `pickup_datetime` range filter |
| `sql/athena/maintenance.sql` | Weekly Iceberg `OPTIMIZE` + `VACUUM` statements across Silver and Gold tables |
| `sql/athena/ddl/mart_fare_anomaly.sql` | Iceberg DDL for Phase 7 flagged fare anomalies (`year_month` partitioned) |
| `sql/athena/monthly_psi_drift.sql` | Single-scan Athena Engine v3 multi-array `UNNEST` PSI drift monitoring (9 features × 4 months) |

## Usage (`scripts/run_athena_marts.py`, `run_fare_anomaly_mart.py`, `run_monthly_psi_drift.py`)

Run against the cost-bounded `taxi-dev-bi` workgroup (enforced 10 GiB per-query scan limit):

```bash
# Bootstrap view + Iceberg mart tables, populate all 4 months, and reconcile against fact_trips
uv run --group etl python scripts/run_athena_marts.py \
  --bucket <data-lake-bucket> \
  --bootstrap \
  --months 2015-01,2016-01,2016-02,2016-03 \
  --reconcile

# Idempotent single-month refresh + reconciliation
uv run --group etl python scripts/run_athena_marts.py \
  --months 2016-02 \
  --reconcile

# Manual Iceberg compaction & vacuum across Silver and Gold tables
uv run --group etl python scripts/run_athena_marts.py --maintain

# Load Phase 7 fare anomaly Iceberg mart from staging Parquet
uv run python scripts/run_fare_anomaly_mart.py --bucket <data-lake-bucket>

# Run single-scan Athena Engine v3 Monthly PSI Drift report
uv run python scripts/run_monthly_psi_drift.py --bucket <data-lake-bucket>
```
