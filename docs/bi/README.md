# BI & Analytics Documentation

Documentation for the **Phase 5** analytics layer on Amazon Athena (`taxi-dev-bi`, Engine v3) and Power BI (Import mode over pre-aggregated Apache Iceberg marts).

- **[Power BI & Athena BI Guide](powerbi-athena-guide.md)** — Zero-DirectQuery Import policy, read-only IAM & ODBC v2 DSN setup, Power Query `YearMonthFilter` parameter, star-model relationships, canonical DAX measures, 3-page dashboard blueprint with live preview, Gateway refresh, and DuckDB / Superset alternatives.
- **[Athena Query Cost Benchmarks & Iceberg Maintenance](athena-cost-and-maintenance.md)** — Measured scan sizes & USD costs for the 4 marts (46.1M trips), partition-pruning guidance, verified end-to-end `taxi-dev-etl` execution, and weekly `OPTIMIZE`/`VACUUM` benchmarks.
- **[Data Dictionary](../data-dictionary.md)** — Table grain, PK/FKs, and canonical BI metric definitions.
- **[Athena SQL Catalog](../../sql/README.md)** — `vw_trip_enriched`, mart DDLs, parameterized idempotent inserts, and `scripts/run_athena_marts.py`.
