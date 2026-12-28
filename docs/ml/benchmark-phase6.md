# Phase 6 ML Benchmark Report (`taxi-dev-ml-prepare` & `taxi-dev-ml-train`)

Empirical results from running the reproducible AWS Glue 5.0 ML pipeline on all `46,131,658` Gold rows (`2015-01`, `2016-01`, `2016-02`, `2016-03`) using feature contract [fare_features_v3.yaml](../../contracts/ml/fare_features_v3.yaml) (31 features: 28 numeric + 3 categorical) and strict temporal splitting (`train`: `2015-01`, `2016-01`, `2016-02-01..14`; `val`: `2016-02-15..29`; `test`: `2016-03-01..31`).

---

## 1. Lineage & Cloud Runs

| Stage | AWS Glue Job | Run ID | Duration | Artifact / Snapshot |
|---|---|---|---|---|
| **Prepare & Drift** | `taxi-dev-ml-prepare` (4 × `G.1X`) | `jr_725fd2b06d9859c5df8bd2330aa4f8cac6cf9c974d386e767e76194882589e5e` | `524s` | `taxi_gold.mart_ml_trip_features` (`snapshot_id: 3648004426419066954`) |
| **Train & Benchmark** | `taxi-dev-ml-train` (2 × `G.2X`) | `jr_d9a7e647bc6e960596614216966f57a18685d99c9c89f2a4d56cdeaa4f65e067` | `1066s` | `champion_model.joblib` (`12.3 MB`), `quantile_models.joblib` (`9.2 MB`) |
| **MLflow Tracking (S3)** | `taxi_ml.tracking` (serverless FileStore) | `86dee8c7035846e29a92789c00679247` | — | `s3://taxi-dev-lake-472125991652/models/mlflow/` (`git_commit: 8044e408`) |

---

## 2. Preprocessing Funnel & PSI Drift (`mart_ml_trip_features`)

- **Row funnel:** `46,131,658` raw Gold rows → `45,945,291` Tier-1 valid (`99.60%`) → `45,701,495` Tier-2 clean (`99.07%`).
  - Tier-1 drops: `payment_type=159,898`, `distance_bounds=24,687`, `fare_below_min=2,342`, `unknown_rate_code=426`, `geo_or_haversine=13`.
  - Tier-2 flags (excluded from `train`/`val`/`test_clean`, retained in `test_full_valid`): `gps_ratio=211,142`, `speed=33,804`, `std_meter=10,990`, `fare_gt_250=161`.
- **PSI drift (all `stable`, `< 0.10`):**
  - 11-month gap (`2015-01` vs `2016-01..02`): `fare_amount=0.0029`, `trip_distance_miles=0.0015`, `distance_bucket=0.0009`, `pickup_hour=0.0006`, `rate_code_name=0.0003`.
  - Test shift (`2016-01..02` vs `2016-03`): `fare_amount=0.0018`, `trip_distance_miles=0.0010`, `distance_bucket=0.0009`, `pickup_hour=0.0008`, `rate_code_name=0.0001`.
- **Stratified Parquet splits:** `train=2,506,120`, `val=501,005`, `test_clean=502,075`, `test_full_valid=502,180`.

---

## 3. Feature Selection & `2015-01` Gap Ablation (Validation Split)

| Experiment | Features / Weight | Val RMSE | Val MAE | Val R² |
|---|---:|---:|---:|---:|
| `core_10` | 10 | 2.2189 | 1.2432 | 0.9538 |
| `core_plus_temporal_16` | 16 | 2.0806 | 1.0673 | 0.9594 |
| **`full_v3_31`** | **31** | **2.0178** | **1.0334** | **0.9618** |
| `w_2015 = 0.0` (2016 only) | 281,910 rows | 2.0619 | 1.0263 | 0.9601 |
| `w_2015 = 0.5` | 500,000 rows | 2.0230 | 1.0294 | 0.9616 |
| **`w_2015 = 1.0` (selected)** | **500,000 rows** | **2.0178** | **1.0334** | **0.9618** |

**Top 10 permutation importances (val RMSE delta):** `trip_distance_miles` (`+7.7645`), `rate_code_name` (`+3.6388`), `haversine_dist` (`+1.5430`), `detour_ratio` (`+0.2826`), `hour_cos` (`+0.1580`), `dropoff_rot_x` (`+0.0893`), `pickup_rot_x` (`+0.0806`), `is_weekend` (`+0.0648`), `weekday` (`+0.0634`), `pickup_hour` (`+0.0623`). Bottom feature: `vendor_name` (`-0.0058`).

---

## 4. Model Benchmark (Champion selected strictly by `val.rmse`)

| Model | Val RMSE | Test Clean RMSE | Test Clean MAE | Test Clean R² | Test Full Valid RMSE |
|---|---:|---:|---:|---:|---:|
| `heuristic_tariff` | 4.1281 | 4.2539 | 2.7298 | 0.8354 | 4.3560 |
| `huber_log1p` *(linear)* | 25.8344 | 26.0194 | 3.4917 | -5.1577 | 27.1063 |
| `lgbm_huber` | 1.9308 | 1.9939 | **0.9750** | 0.9638 | 2.1585 |
| `xgb_hist_log1p` | 1.8552 | 1.8881 | 1.0003 | 0.9676 | **2.0575** |
| **`lgbm_log1p_l2` (Champion)** | **1.8548** | **1.8841** | 1.0012 | **0.9677** | 2.0622 |

> *Comparison note:* `huber_log1p` diverges under `exp()` on extreme coordinate/distance inputs. On the **488,784 `Standard Rate` trips (`97.4%`)**, `lgbm_log1p_l2` achieves **RMSE `$1.5139` / MAE `$0.9605` / R² `0.9643`**, outperforming the legacy random-split GBR (`RMSE $1.5578 / MAE $1.1025 / R² 0.8084`).

---

## 5. Segment Breakdown (`lgbm_log1p_l2` on `test_clean`)

| Segment | Rows | RMSE (USD) | MAE (USD) | R² |
|---|---:|---:|---:|---:|
| `metered_or_flat_rate` | 501,258 | 1.5799 | 0.9748 | 0.9759 |
| `negotiated_fare` | 817 | 25.4961 | 17.1981 | 0.4765 |
| `Standard Rate` | 488,784 | 1.5139 | 0.9605 | 0.9643 |
| `JFK` | 10,667 | 2.1019 | 1.1829 | -4.5635 |
| `Newark` | 1,199 | 4.2202 | 2.7638 | 0.9607 |
| `lt_1mi` | 114,092 | 1.6441 | 0.6576 | 0.7963 |
| `1_3mi` | 250,262 | 1.5973 | 0.9194 | 0.7665 |
| `3_10mi` | 109,473 | 2.0472 | 1.3389 | 0.8845 |
| `gt_10mi` | 28,248 | 3.6509 | 1.8048 | 0.9051 |
| `night` | 167,435 | 1.8296 | 0.8301 | 0.9690 |
| `off_peak_day` | 193,838 | 1.9477 | 1.0787 | 0.9675 |
| `rush_hour` | 140,802 | 1.8587 | 1.0978 | 0.9663 |

*(Note: Just `817` `Negotiated Fare` trips — `0.16%` of `test_clean` — account for raising overall RMSE from `$1.58` to `$1.88`.)*

---

## 6. Conformal Quantile Intervals (`p10`/`p50`/`p90` + CQR) & OSRM Sensitivity

- **CQR calibration (`alpha=0.20`, target `80%`):** `q_hat = -$0.000625`.
  - `test_clean_cqr`: **`coverage_80 = 79.33%`**, median width **`$2.60`**, **`crossing_rate = 0.00%`** (eliminating the `1.00%` raw quantile crossings).
  - `test_full_valid_cqr`: **`coverage_80 = 79.25%`**, median width **`$2.60`**, **`crossing_rate = 0.00%`**.
- **OSRM distance perturbation (`test_clean`, 100k sample):**
  - `+0%`: RMSE `2.0424` / MAE `1.0090`
  - `±5%`: RMSE `2.1077–2.1276` (~3–4% increase)
  - `±10%`: RMSE `2.3153–2.3182` (~13% increase)
