# Static Dimension Seeds

Static CSV seed tables versioned in Git, uploaded to S3 (`reference/`), and loaded idempotently into Gold Iceberg dimension tables (**Phase 3**):

- [`dim_vendor.csv`](dim_vendor.csv) → `taxi_gold.dim_vendor`
- [`dim_payment_type.csv`](dim_payment_type.csv) → `taxi_gold.dim_payment_type`
- [`dim_rate_code.csv`](dim_rate_code.csv) → `taxi_gold.dim_rate_code`

Each static dimension includes the `-1` (`Unknown`) sentinel member defined in [contracts/gold/star_schema_v2.yaml](../contracts/gold/star_schema_v2.yaml).
