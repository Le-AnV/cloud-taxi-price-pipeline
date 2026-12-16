# Static Dimension Seeds

This directory will hold static CSV seed tables uploaded to S3 (`reference/`) and loaded into Gold dimension tables in **Phase 3**:

- `dim_vendor.csv`
- `dim_payment_type.csv`
- `dim_rate_code.csv`

Each static dimension includes the `-1` (`Unknown`) sentinel member defined in [contracts/gold/star_schema_v2.yaml](../contracts/gold/star_schema_v2.yaml).
