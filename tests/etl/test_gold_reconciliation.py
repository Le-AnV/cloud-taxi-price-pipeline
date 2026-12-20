"""Unit tests for Phase 3 Task 3 Gold RI & financial reconciliation assertions."""

from __future__ import annotations

import importlib
import json
import sys
from datetime import UTC, datetime

import pytest

from taxi_etl.silver_to_gold.reconciliation import (
    evaluate_reconciliation,
    format_reconciliation_failure,
)


def test_reconciliation_module_imports_without_glue_or_spark() -> None:
    assert importlib.import_module("taxi_etl.silver_to_gold.reconciliation") is not None
    assert "awsglue" not in sys.modules
    assert "pyspark" not in sys.modules


def test_evaluate_reconciliation_pass_and_failure_modes() -> None:
    zero_orphans = {
        "pickup_date_key": 0,
        "dropoff_date_key": 0,
        "pickup_time_key": 0,
        "pickup_location_key": 0,
        "dropoff_location_key": 0,
        "vendor_key": 0,
        "payment_type_key": 0,
        "rate_code_key": 0,
    }
    ts = datetime(2026, 12, 20, 6, 0, 0, tzinfo=UTC)

    ok = evaluate_reconciliation(
        batch_id="gold-run-1",
        job_name="taxi-dev-silver-to-gold",
        job_run_id="jr_1",
        batch_months=["2016-02"],
        silver_row_count=100,
        gold_row_count=100,
        silver_total_amount=1520.50,
        gold_total_amount=1520.504,
        orphan_fk_counts=zero_orphans,
        generated_at=ts,
    )
    assert ok.passed is True
    assert ok.row_count_matches is True
    assert ok.total_amount_matches is True
    assert ok.generated_at == "2026-12-20T06:00:00Z"

    count_mismatch = evaluate_reconciliation(
        batch_id="gold-run-2",
        job_name="taxi-dev-silver-to-gold",
        job_run_id="jr_2",
        batch_months=["2016-02"],
        silver_row_count=100,
        gold_row_count=99,
        silver_total_amount=1520.50,
        gold_total_amount=1520.50,
        orphan_fk_counts=zero_orphans,
        generated_at=ts,
    )
    assert count_mismatch.passed is False
    assert count_mismatch.row_count_matches is False

    amount_mismatch = evaluate_reconciliation(
        batch_id="gold-run-3",
        job_name="taxi-dev-silver-to-gold",
        job_run_id="jr_3",
        batch_months=["2016-02"],
        silver_row_count=100,
        gold_row_count=100,
        silver_total_amount=1520.50,
        gold_total_amount=1525.50,
        orphan_fk_counts=zero_orphans,
        generated_at=ts,
    )
    assert amount_mismatch.passed is False
    assert amount_mismatch.total_amount_matches is False

    orphan_fail = evaluate_reconciliation(
        batch_id="gold-run-4",
        job_name="taxi-dev-silver-to-gold",
        job_run_id="jr_4",
        batch_months=["2016-02"],
        silver_row_count=100,
        gold_row_count=100,
        silver_total_amount=1520.50,
        gold_total_amount=1520.50,
        orphan_fk_counts={**zero_orphans, "rate_code_key": 3},
        generated_at=ts,
    )
    assert orphan_fail.passed is False
    msg = format_reconciliation_failure(orphan_fail)
    assert msg.startswith("Gold reconciliation failed: ")
    parsed = json.loads(msg.split(": ", 1)[1])
    assert parsed["orphan_fk_counts"]["rate_code_key"] == 3


def test_evaluate_reconciliation_rejects_negative_inputs() -> None:
    with pytest.raises(ValueError, match="Row counts"):
        evaluate_reconciliation(
            batch_id="b",
            job_name="j",
            job_run_id="r",
            batch_months=[],
            silver_row_count=-1,
            gold_row_count=0,
            silver_total_amount=0.0,
            gold_total_amount=0.0,
            orphan_fk_counts={},
        )
    with pytest.raises(ValueError, match="Orphan count"):
        evaluate_reconciliation(
            batch_id="b",
            job_name="j",
            job_run_id="r",
            batch_months=[],
            silver_row_count=0,
            gold_row_count=0,
            silver_total_amount=0.0,
            gold_total_amount=0.0,
            orphan_fk_counts={"vendor_key": -1},
        )
