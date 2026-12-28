"""Unit tests for serverless MLflow tracking & lineage logging."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from taxi_ml.tracking import flatten_report_metrics, log_benchmark_to_mlflow


def _sample_report() -> dict:
    return {
        "feature_contract_version": "3.0.0",
        "feature_count": 31,
        "mart_iceberg_snapshot_id": "3648004426419066954",
        "selected_2015_weight": 1.0,
        "champion_model": "lgbm_log1p_l2",
        "champion_selection_criterion": "lowest val.rmse (no test peeking)",
        "rows": {
            "train_pool": 2506120,
            "train_used": 2506120,
            "val": 501005,
            "test_clean": 502075,
            "test_full_valid": 502180,
        },
        "feature_group_ablation_val": {
            "core_10": {"rmse": 2.2189, "mae": 1.2432, "r2": 0.9538},
            "full_v3_31": {"rmse": 2.0178, "mae": 1.0334, "r2": 0.9618},
        },
        "year_2015_weight_ablation_val": {
            "w_2015_1.0": {"rmse": 2.0178, "mae": 1.0334},
        },
        "models": {
            "lgbm_log1p_l2": {
                "val": {"rmse": 1.8548, "mae": 0.9689, "r2": 0.9677},
                "test_clean": {
                    "rmse": 1.8841,
                    "mae": 1.0012,
                    "r2": 0.9677,
                    "wape": 0.08,
                    "median_ae": 0.65,
                    "p95_ae": 2.9,
                },
                "test_full_valid": {"rmse": 2.0622, "mae": 1.03, "r2": 0.96},
            },
            "heuristic_tariff": {
                "val": {"rmse": 4.12, "mae": 2.62, "r2": 0.84},
                "test_clean": {"rmse": 4.25, "mae": 2.72, "r2": 0.83},
            },
        },
        "segment_evaluation": {
            "champion_test_clean": {
                "by_rate_code": {"Standard Rate": {"rmse": 1.5139, "mae": 0.9605}},
                "metered_vs_negotiated": {
                    "metered_or_flat_rate": {"rmse": 1.5799},
                    "negotiated_fare": {"rmse": 25.4961},
                },
                "by_time_regime": {
                    "rush_hour": {"mae": 1.0978},
                    "night": {"mae": 0.8301},
                },
            }
        },
        "quantile_cqr": {
            "cqr_q_hat_usd": -0.000625,
            "test_clean_cqr": {
                "coverage_80": 0.7933,
                "median_interval_width": 2.6033,
                "crossing_rate": 0.0,
            },
            "test_full_valid_cqr": {"coverage_80": 0.7925},
        },
    }


def test_flatten_report_metrics_extracts_expected_keys() -> None:
    report = _sample_report()
    report["models"]["lgbm_log1p_l2"]["val"]["p95_ae"] = float("nan")
    flat = flatten_report_metrics(report)

    assert flat["champion_test_clean_rmse"] == pytest.approx(1.8841)
    assert flat["ablation_full_v3_31_val_rmse"] == pytest.approx(2.0178)
    assert flat["seg_standard_rate_rmse"] == pytest.approx(1.5139)
    assert flat["seg_negotiated_rmse"] == pytest.approx(25.4961)
    assert flat["cqr_test_clean_coverage_80"] == pytest.approx(0.7933)
    assert "champion_val_p95_ae" not in flat


def test_log_benchmark_to_mlflow_records_lineage_and_artifacts(tmp_path: Path) -> None:
    mlflow = pytest.importorskip("mlflow")

    report = _sample_report()
    report_path = tmp_path / "benchmark_report.json"
    model_path = tmp_path / "champion_model.joblib"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    model_path.write_bytes(b"dummy-model-bytes")

    tracking_uri = (tmp_path / "mlruns").as_uri()
    run_id = log_benchmark_to_mlflow(
        report,
        [report_path, model_path],
        tracking_uri=tracking_uri,
        experiment_name="test-taxi-fare",
        git_commit_sha="abc123def456",
        run_name="unit-test-run",
    )

    client = mlflow.MlflowClient(tracking_uri=tracking_uri)
    run = client.get_run(run_id)
    assert run.data.tags["feature_contract_version"] == "3.0.0"
    assert run.data.tags["iceberg_snapshot_id"] == "3648004426419066954"
    assert run.data.tags["git_commit_sha"] == "abc123def456"
    assert run.data.tags["champion_model"] == "lgbm_log1p_l2"
    assert run.data.params["feature_count"] == "31"
    assert run.data.params["selected_2015_weight"] == "1.0"
    assert run.data.metrics["champion_test_clean_rmse"] == pytest.approx(1.8841)
    assert run.data.metrics["cqr_test_clean_coverage_80"] == pytest.approx(0.7933)

    artifacts = {a.path for a in client.list_artifacts(run_id)}
    assert {"benchmark_report.json", "champion_model.joblib"}.issubset(artifacts)
