# Runbook: Bronze Ingestion & Verification

Bronze stores raw, immutable NYC Yellow Taxi CSV files in S3 matching [`contracts/bronze/yellow_tripdata_v1.yaml`](../../contracts/bronze/yellow_tripdata_v1.yaml).

## Target S3 Layout

```text
s3://taxi-dev-lake-<ACCOUNT_ID>/bronze/yellow_tripdata/year=2015/month=01/yellow_tripdata_2015-01.csv
s3://taxi-dev-lake-<ACCOUNT_ID>/bronze/yellow_tripdata/year=2016/month=01/yellow_tripdata_2016-01.csv
s3://taxi-dev-lake-<ACCOUNT_ID>/bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv
s3://taxi-dev-lake-<ACCOUNT_ID>/bronze/yellow_tripdata/year=2016/month=03/yellow_tripdata_2016-03.csv
```

## Data Sources

- **Kaggle mirror (exact 4 legacy lat/lon CSVs):** [NYC Yellow Taxi Trip Data (Elemento)](https://www.kaggle.com/datasets/elemento/nyc-yellow-taxi-trip-data)
- **Official upstream source:** [NYC TLC Trip Record Data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)

## Uploading Without Persisting Data Locally

To avoid keeping multi-gigabyte CSV datasets on local disk:

- **Option A — Stream from Kaggle CLI via `/tmp` and delete immediately per file:**
  ```bash
  BUCKET="taxi-dev-lake-<ACCOUNT_ID>"
  # Requires ~/.kaggle/kaggle.json
  for ym in 2015-01 2016-01 2016-02 2016-03; do
    year="${ym%-*}"
    month="${ym#*-}"
    file="yellow_tripdata_${ym}.csv"
    kaggle datasets download -d elemento/nyc-yellow-taxi-trip-data -f "$file" -p /tmp --unzip
    aws s3 cp "/tmp/${file}" "s3://${BUCKET}/bronze/yellow_tripdata/year=${year}/month=${month}/${file}"
    rm -f "/tmp/${file}" "/tmp/${file}.zip"
  done
  ```

- **Option B — Stream a small synthetic/demo CSV directly via stdin** (for pipeline smoke tests without downloading full datasets):
  ```bash
  aws s3 cp - "s3://${BUCKET}/bronze/yellow_tripdata/year=2015/month=01/yellow_tripdata_2015-01.csv"
  ```

## Verify Against Bronze Contract

```bash
uv run python scripts/verify_bronze.py --bucket "taxi-dev-lake-<ACCOUNT_ID>"
```

The script checks that all 4 target keys exist, are non-empty, match the `s3_key_pattern` regex, and have the exact 19 header columns defined in `contracts/bronze/yellow_tripdata_v1.yaml`.
