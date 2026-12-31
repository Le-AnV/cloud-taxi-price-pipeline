# Phase 7 Task 1 — ML Extensions & Monthly PSI Drift Report

Empirical results from executing the Phase 7 Task 1 (`#35`) ML extensions on **AWS Glue 5.0** and **Amazon Athena Engine v3** (`taxi-dev-bi`) against Gold Iceberg snapshot `7131194962941696609` (`mart_ml_trip_features`, [fare_features_v3.yaml](../../contracts/ml/fare_features_v3.yaml)) and `taxi_gold.mart_hourly_demand`.

---

## 1. Lineage & Cloud Runs

| Stage | Compute | Run / Query ID | Duration / Scan | Output Artifact |
|---|---|---|---|---|
| **Prepare (`duration_minutes` + `hourly_demand`)** | `taxi-dev-ml-prepare` (4 × `G.1X`) | `jr_0b40d94ad02090604c51906ced0696a73e5b3197ee2deaf79c5cd38a7434b4a6` | `530s` | `mart_ml_trip_features` (`snapshot_id: 7131194962941696609`), `hourly_demand` (`416,527` rows) |
| **Train Extensions (`eta`, `demand`, `anomaly`)** | `taxi-dev-ml-train` (2 × `G.2X`) | `jr_3e05c7c0252ef5d5cf9575d55c1db6661e0f24709894867a561d1bbcf9bac18c` | `890s` | `models/{eta,demand,anomaly}_benchmarks/latest/` |
| **ETA Model Registry (`v1`)** | `taxi_ml.registry` | MLflow `8941a0804d914aa98db893c3297e8fce` | — | `s3://taxi-dev-lake-472125991652/models/eta/v1/` (`13.0 MiB`, `nyc-taxi-eta-xgb`) |
| **Anomaly Iceberg Mart** | Athena `taxi-dev-bi` (`run_fare_anomaly_mart.py`) | `72ee28ec-77e3-4f1f-90d7-e39f3230f1d2` | `4.42 MiB` (`$0.000021`) | `taxi_gold.mart_fare_anomaly` (`32,008` rows) |
| **Monthly PSI Drift** | Athena `taxi-dev-bi` (`run_monthly_psi_drift.py`) | `f05c18ba-fb06-4992-bb41-dd2d6a98acb7` | `15.47s`, `4,883.39 MiB` (`$0.023286`) | `s3://taxi-dev-lake-472125991652/models/ml_reports/psi_drift/latest.json` |

---

## 2. ETA Model (`duration_minutes`) Benchmark & CQR Intervals

Trained strictly on the 31 leak-free pre-trip features from [fare_features_v3.yaml](../../contracts/ml/fare_features_v3.yaml) (`duration_minutes` remains in `PROHIBITED_ML_FEATURES` for fare models and is used solely as target here). Splits: `train=2,506,120`, `val=501,005`, `test_clean=502,075`, `test_full_valid=502,180`. Champion selected strictly by lowest `val.rmse`.

| Model | Val RMSE (min) | Test Clean RMSE | Test Clean MAE | Test Clean R² | Test Full Valid RMSE |
|---|---:|---:|---:|---:|---:|
| `heuristic_speed_eta` | 10.9527 | 10.9692 | 5.7816 | -0.0921 | 11.0748 |
| `lgbm_eta_huber` | 4.0695 | 4.3159 | 2.4570 | 0.8309 | 4.5643 |
| `lgbm_eta_log1p_l2` | 3.8772 | 4.0582 | 2.3998 | 0.8505 | 4.3199 |
| **`xgb_eta_hist_log1p` (Champion)** | **3.8736** | **4.0486** | **2.3955** | **0.8512** | **4.3113** |

- **Conformal Quantile Intervals (`p10`/`p50`/`p90` + CQR, target `80%`):** `q_hat = -0.080324 min`.
  - `test_clean_cqr`: **`coverage_80 = 79.22%`**, median width **`6.16 min`**, **`crossing_rate = 0.00%`**.
  - `test_full_valid_cqr`: **`coverage_80 = 79.08%`**, median width **`6.15 min`**, **`crossing_rate = 0.00%`**.
- **Segment Highlights (`xgb_eta_hist_log1p` on `test_clean`):**
  - `lt_1mi` (`114,092` rows): RMSE `2.00 min` / MAE `1.31 min`
  - `1_3mi` (`250,262` rows): RMSE `3.16 min` / MAE `2.07 min`
  - `3_10mi` (`109,473` rows): RMSE `5.28 min` / MAE `3.41 min`
  - `gt_10mi` (`28,248` rows): RMSE `8.85 min` / MAE `5.76 min`
  - `night` RMSE `3.78 min` vs `rush_hour` RMSE `4.14 min` vs `off_peak_day` RMSE `4.20 min`.

---

## 3. Hourly Grid Demand Forecasting (`mart_hourly_demand`)

Target: **`avg_hourly_trips`** (`trip_count / weekday_occurrences_in_month`, normalizing 29-day February 2016 vs 31-day January/March). Strictly causal expanding-window lags:
- `train` (`2016-01`, `105,617` rows): lag profiles from `2015-01` only.
- `val` (`2016-02`, `101,010` rows): lag profiles from `2015-01 + 2016-01`.
- `test` (`2016-03`, `102,368` rows): lag profiles from `2015-01 + 2016-01 + 2016-02`.

MLflow run: `347aaf1bd6654646ab04a2599880043a`.

| Model | Val RMSE | Test RMSE | Test MAE | Test R² |
|---|---:|---:|---:|---:|
| `xgb_demand_poisson` | 17.2623 | 16.7004 | 5.2462 | 0.9418 |
| `lgbm_demand_poisson` | 17.0230 | 16.4144 | 5.1875 | 0.9438 |
| `seasonal_persistence_baseline` | 15.0133 | 14.0925 | **4.0128** | 0.9585 |
| **`lgbm_demand_log1p_l2` (Champion)** | **14.0814** | **13.9081** | 4.4764 | **0.9596** |

- **By demand tier (`test`):** `low_lt_5` (`70,879` rows) RMSE `0.94` / MAE `0.47`; `mid_5_50` (`17,067` rows) RMSE `6.06` / MAE `4.07`; `high_ge_50` (`14,422` rows) RMSE `36.40` / MAE `24.64` (WAPE `15.22%`, R² `0.8912`).

---

## 4. Fare Anomaly Mart (`taxi_gold.mart_fare_anomaly`)

Scored `1,500,000` trips (`500,000` each from `train`, `val`, `test_full_valid`) using the live Phase 6 champion fare model (`s3://taxi-dev-lake-472125991652/models/fare/v1/model.joblib`), combining per-rate-code robust residual z-score (`|z| >= 3.5` and `|residual| >= $5.00`) with multivariate `IsolationForest` (`contamination=0.01`).

- **Flagged anomalies:** **`32,008`** (`2.13%`), MLflow run `82f6f900753844158f816975a5ce7010`.
- **By type:** `MULTIVARIATE_IFOREST` (`14,533`), `OVERCHARGE_RESIDUAL` (`14,352`), `BOTH_RESIDUAL_AND_IFOREST` (`2,140`), `UNDERCHARGE_RESIDUAL` (`983`).
- **By severity:** `HIGH` (`17,221`), `MEDIUM` (`14,787`).
- **By month:** `2015-01` (`3,353`), `2016-01` (`4,434`), `2016-02` (`12,186`), `2016-03` (`12,035`).
- **By rate code:** `Standard Rate` (`18,911`), `JFK` (`10,253`), `Newark` (`1,253`), `Negotiated Fare` (`1,224`), `Nassau or Westchester` (`332`), `Group Ride` (`35`).
- **Athena Iceberg table:** `taxi_gold.mart_fare_anomaly` (partitioned by `year_month`, `s3://taxi-dev-lake-472125991652/gold/marts/mart_fare_anomaly/`, Power BI Import-ready).

---

## 5. Monthly PSI Drift Report (`sql/athena/monthly_psi_drift.sql`)

Single-scan Athena Engine v3 query over all `45,701,495` Tier-2 clean rows in `taxi_gold.mart_ml_trip_features`, comparing 9 features (6 numeric + 3 categorical) across all 4 months against baseline **`2016-01`** (`36/36` comparisons **`stable`**, `< 0.10`):

| Feature | Type | `2015-01` PSI | `2016-01` PSI (base) | `2016-02` PSI | `2016-03` PSI | Status |
|---|---|---:|---:|---:|---:|---|
| `duration_minutes` | numeric | 0.008272 | 0.000000 | 0.000422 | 0.002701 | `stable` |
| `fare_amount` | numeric | 0.003221 | 0.000000 | 0.000354 | 0.001949 | `stable` |
| `trip_distance_miles` | numeric | 0.001815 | 0.000000 | 0.000313 | 0.000778 | `stable` |
| `haversine_dist` | numeric | 0.001580 | 0.000000 | 0.000395 | 0.001014 | `stable` |
| `distance_bucket` | categorical | 0.001274 | 0.000000 | 0.000238 | 0.000649 | `stable` |
| `detour_ratio` | numeric | 0.000747 | 0.000000 | 0.000030 | 0.000182 | `stable` |
| `rate_code_name` | categorical | 0.000503 | 0.000000 | 0.000138 | 0.000023 | `stable` |
| `vendor_name` | categorical | 0.000478 | 0.000000 | 0.000017 | 0.000067 | `stable` |
| `pickup_hour` | numeric | 0.000344 | 0.000000 | 0.001295 | 0.001925 | `stable` |
