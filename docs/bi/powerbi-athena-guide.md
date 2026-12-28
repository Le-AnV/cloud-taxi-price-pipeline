# Power BI & Athena BI Guide

Guide for connecting **Power BI Desktop / Service** (and cross-platform Linux/macOS alternatives) to the **NYC Yellow Taxi Lakehouse** through the cost-bounded Amazon Athena workgroup **`taxi-dev-bi`**.

All canonical metric definitions match [docs/data-dictionary.md](../data-dictionary.md). For Athena query cost benchmarks and Iceberg maintenance details, see [athena-cost-and-maintenance.md](athena-cost-and-maintenance.md).

---

## 1. Connection Policy: Import Mode Only (Zero DirectQuery)

> **Policy:** Power BI MUST use **Import mode** over the 4 pre-aggregated Iceberg analytics marts in `taxi_gold`. **Never use DirectQuery** against the 46.1M-row `taxi_gold.fact_trips` table or `vw_trip_enriched` view.

| Table | Role | Row Count (4 months) | Import Scan Size | Refresh Policy |
|---|---|---:|---:|---|
| `taxi_gold.mart_daily_kpi` | Daily KPIs, revenue, rush-hour & card-tip numerators | `122` | `0.005 MiB` | Import |
| `taxi_gold.mart_hourly_demand` | Day-of-week × hour × 500m grid demand | `416,527` | `1.039 MiB` | Import |
| `taxi_gold.mart_payment_mix` | Payment type × rush-hour economics | `34` | `0.002 MiB` | Import |
| `taxi_gold.mart_rate_code_mix` | Rate code × rush-hour economics | `56` | `0.002 MiB` | Import |

Total full-mart dashboard query scan across all 4 marts: **`1.047 MiB` (est. `$0.000005` per refresh at `$5.00/TiB`)**.

---

## 2. IAM Least-Privilege & Athena ODBC v2 Setup

### 2.1 Attach the Read-Only BI Policy
Terraform (`infra/modules/athena_bi`) provisions a dedicated read-only IAM policy exposed as output `athena_bi_readonly_policy_arn` (`taxi-dev-athena-bi-readonly`). Attach it to the IAM user or role used by Power BI:

```bash
POLICY_ARN="$(terraform -chdir=infra/envs/dev output -raw athena_bi_readonly_policy_arn)"
aws iam attach-user-policy --user-name powerbi-athena-reader --policy-arn "$POLICY_ARN"
```

This policy grants read-only Athena execution strictly inside workgroup `taxi-dev-bi` and read access to `taxi_silver`/`taxi_gold` catalog metadata and S3 prefixes. The workgroup enforces **Engine v3**, SSE-S3 results under `s3://<data_lake_bucket>/athena-results/`, and a **10 GiB per-query scan limit** server-side.

### 2.2 Configure the AWS Athena ODBC v2 DSN (Windows)
1. Install the **Amazon Athena ODBC Driver v2** (64-bit) on the Windows machine running Power BI Desktop (and the On-Premises Data Gateway host, if scheduling Service refreshes).
2. Open **ODBC Data Source Administrator (64-bit)** → **System DSN** → **Add** → **Amazon Athena ODBC (x64)** with:
   - **Data Source Name (DSN):** `TaxiDevBiAthena`
   - **AWS Region:** `us-east-1`
   - **Catalog:** `AwsDataCatalog`
   - **Schema / Database:** `taxi_gold`
   - **Workgroup:** `taxi-dev-bi`
   - **Authentication Type:** `IAM Credentials` (access key for `powerbi-athena-reader`) or `IAM Profile`
   - *(Leave S3 Output Location blank — `taxi-dev-bi` enforces `s3://<data_lake_bucket>/athena-results/` server-side.)*
3. In Power BI Desktop: **Get Data** → **Amazon Athena** (or **ODBC**) → select DSN `TaxiDevBiAthena` → **Data Connectivity mode: Import**.

---

## 3. Power Query M Parameter (`YearMonthFilter`)

To restrict imports to specific months and preserve Iceberg partition pruning on `year_month`, define a text parameter **`YearMonthFilter`** (e.g., default `"2016-02"` or `"ALL"`) in **Power Query Editor** → **Manage Parameters**:

```powerquery
let
    Source = Odbc.DataSource("dsn=TaxiDevBiAthena", [HierarchicalNavigation = true]),
    AwsDataCatalog = Source{[Name = "AwsDataCatalog", Kind = "Database"]}[Data],
    TaxiGold = AwsDataCatalog{[Name = "taxi_gold", Kind = "Schema"]}[Data],
    BaseTable = TaxiGold{[Name = "mart_daily_kpi", Kind = "Table"]}[Data],
    FilteredRows =
        if YearMonthFilter = "ALL" or YearMonthFilter = null then
            BaseTable
        else
            Table.SelectRows(BaseTable, each [year_month] = YearMonthFilter)
in
    FilteredRows
```

Replicate this pattern for `mart_hourly_demand`, `mart_payment_mix`, and `mart_rate_code_mix`.

---

## 4. Star-Model Relationships in Power BI

Keep relationships **Single-direction (`1:*`)** from dimension tables to the imported marts:

- **`DimYearMonth`** *(calculated table or M distinct list of `year_month` values)*:
  - `DimYearMonth[year_month]` `1 ── *` `mart_daily_kpi[year_month]`
  - `DimYearMonth[year_month]` `1 ── *` `mart_hourly_demand[year_month]`
  - `DimYearMonth[year_month]` `1 ── *` `mart_payment_mix[year_month]`
  - `DimYearMonth[year_month]` `1 ── *` `mart_rate_code_mix[year_month]`
- **`dim_date`** *(optional Import from `taxi_gold.dim_date`, `1,462` rows)*:
  - `dim_date[date_key]` `1 ── *` `mart_daily_kpi[pickup_date_key]`
- **`dim_payment_type`** *(optional Import from `taxi_gold.dim_payment_type`, `7` rows)*:
  - `dim_payment_type[payment_type_key]` `1 ── *` `mart_payment_mix[payment_type_key]`
- **`dim_rate_code`** *(optional Import from `taxi_gold.dim_rate_code`, `7` rows)*:
  - `dim_rate_code[rate_code_key]` `1 ── *` `mart_rate_code_mix[rate_code_key]`

Using `DimYearMonth` as the shared slicer ensures all 4 marts cross-filter consistently across every report page without creating ambiguous many-to-many paths.

---

## 5. Canonical DAX Measures

Never average pre-computed row-level ratios (`fare_per_mile`, `card_tip_percentage`). Always aggregate numerators and denominators first using `DIVIDE(SUM(...), SUM(...))`:

```dax
Total Trips =
SUM(mart_daily_kpi[trip_count])

Total Revenue (USD) =
SUM(mart_daily_kpi[total_revenue_amount])

Rush Hour Share (%) =
100 * DIVIDE(
    SUM(mart_daily_kpi[rush_hour_trip_count]),
    SUM(mart_daily_kpi[trip_count])
)

Fare per Mile (USD/mi) =
DIVIDE(
    SUM(mart_daily_kpi[total_fare_amount]),
    SUM(mart_daily_kpi[total_distance_miles])
)

Credit Card Tip % =
100 * DIVIDE(
    SUM(mart_daily_kpi[card_tip_amount]),
    SUM(mart_daily_kpi[card_fare_amount])
)

Avg Fare per Trip =
DIVIDE(
    SUM(mart_daily_kpi[total_fare_amount]),
    SUM(mart_daily_kpi[trip_count])
)

Avg Trip Distance (mi) =
DIVIDE(
    SUM(mart_daily_kpi[total_distance_miles]),
    SUM(mart_daily_kpi[trip_count])
)

Avg Trip Duration (min) =
DIVIDE(
    SUM(mart_daily_kpi[total_duration_minutes]),
    SUM(mart_daily_kpi[trip_count])
)
```

For `mart_payment_mix` and `mart_rate_code_mix` visuals, define parallel ratios on each mart's own `total_fare_amount`, `total_distance_miles`, `card_tip_amount`, and `card_fare_amount` columns so slicer filtering matches the visual's grain.

---

## 6. Live Analytics Preview & 3-Page Dashboard Blueprint

![BI Analytics Dashboard Preview](../assets/bi_analytics_dashboard_preview.png)

*Live preview rendered directly from `taxi-dev-bi` Iceberg marts (`2015-01` & `2016 Q1`: `46,131,658` trips, `$715.08M` total revenue, `21.34%` credit-card tip rate, `1.047 MiB` scanned).*

### Recommended Power BI Report Pages
1. **Page 1 — Executive Daily KPIs & Monthly Trends** *(source: `mart_daily_kpi`)*
   - KPI Cards: `Total Trips`, `Total Revenue (USD)`, `Fare per Mile (USD/mi)`, `Credit Card Tip %`, `Rush Hour Share (%)`.
   - Line chart: daily trip volume & revenue by `pickup_date`, colored by `year_month` (highlights major events such as the Jan 2015 and Jan 2016 snowstorm dips).
   - Shared `DimYearMonth` slicer and holiday/weekend toggle.
2. **Page 2 — Hourly × Weekday Demand & NYC 500m Grid Hotspots** *(source: `mart_hourly_demand`)*
   - Matrix heatmap: `pickup_day_name` (sorted by `pickup_day_of_week`) × `pickup_hour` (0–23), conditional formatting on `SUM(trip_count)`.
   - Scatter/Bubble Map: `pickup_grid_lat` × `pickup_grid_lon` sized by `trip_count` and colored by `fare_per_mile`, with weekday `is_rush_hour` slicer.
3. **Page 3 — Payment Mix, Card Tipping & Rate Code Economics** *(sources: `mart_payment_mix`, `mart_rate_code_mix`)*
   - Stacked bar chart: trip share by `payment_name`, annotated with canonical card-only `Credit Card Tip %`.
   - Combo bar/line chart (log-scale trips): `rate_code_name` volume vs `Fare per Mile (USD/mi)` highlighting `Standard Rate`, `JFK`, `Newark`, and `Negotiated Fare`.

---

## 7. Refresh Architecture & Cost Guardrails

- **Scheduled Refresh (Power BI Service):** Install the **On-Premises Data Gateway (Standard mode)** on a Windows host with the `TaxiDevBiAthena` System DSN configured. Map the semantic model to the gateway and schedule refresh **after** the `taxi-etl` Step Functions workflow completes (or daily/weekly as appropriate for new monthly drops).
- **Per-Refresh Cost:** With Import mode over the 4 marts, a full 4-month refresh scans **`~1.05 MiB` (`< $0.00001`)** — well under `$0.001` per refresh and 10,000× below the `10 GiB` workgroup cap.
- **No Unbounded Scans:** Even if a user issues an ad-hoc query, `taxi-dev-bi` enforces `bytes_scanned_cutoff_per_query = 10 GiB` (`~$0.05` worst-case cap per query).

---

## 8. Cross-Platform Alternatives (Linux / macOS)

If you are not on Windows with Power BI Desktop, use either option below against the exact same `taxi-dev-bi` workgroup and Iceberg marts:

### Option A: Local DuckDB over S3 Iceberg / Parquet
```sql
INSTALL aws;
INSTALL iceberg;
LOAD aws;
LOAD iceberg;

CREATE SECRET (TYPE S3, PROVIDER CREDENTIAL_CHAIN, REGION 'us-east-1');

SELECT year_month, SUM(trip_count) AS trips, SUM(total_revenue_amount) AS revenue
FROM iceberg_scan('s3://<data_lake_bucket>/gold/marts/mart_daily_kpi')
GROUP BY 1
ORDER BY 1;
```

### Option B: Dockerized Apache Superset / Metabase (`PyAthena`)
Connect Apache Superset (or any SQLAlchemy BI client) using the `PyAthena` URI pinned to `taxi-dev-bi`:

```text
awsathena+rest://@athena.us-east-1.amazonaws.com:443/taxi_gold?s3_staging_dir=s3://<data_lake_bucket>/athena-results/&work_group=taxi-dev-bi
```
