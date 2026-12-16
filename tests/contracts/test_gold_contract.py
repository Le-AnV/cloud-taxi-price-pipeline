"""Contract tests for Gold Star Schema v2 (C3)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLD_CONTRACT = REPO_ROOT / "contracts" / "gold" / "star_schema_v2.yaml"
SILVER_CONTRACT = REPO_ROOT / "contracts" / "silver" / "trips_v1.yaml"


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_gold_star_schema_v2_grain_fks_and_prohibited_columns() -> None:
    gold = _load_yaml(GOLD_CONTRACT)
    silver = _load_yaml(SILVER_CONTRACT)

    assert gold["contract_id"] == "gold.star_schema"
    assert gold["table_format"] == "iceberg"
    assert gold["database"] == "taxi_gold"
    assert gold["unknown_member_key"] == -1

    fact = gold["fact_trips"]
    assert fact["grain"]
    assert fact["primary_key"] == ["trip_id"]

    fact_col_names = [col["name"] for col in fact["columns"]]
    assert len(fact_col_names) == len(set(fact_col_names)), (
        "Duplicate columns in fact_trips"
    )
    fact_col_set = set(fact_col_names)

    prohibited = set(fact["prohibited_columns"])
    assert {"fare_per_mile", "tip_percentage", "is_rush_hour"}.issubset(prohibited)
    assert fact_col_set.isdisjoint(prohibited), (
        f"Prohibited columns found in fact_trips: {fact_col_set & prohibited}"
    )

    dims = gold["dimensions"]
    expected_dims = {
        "dim_date",
        "dim_time",
        "dim_location",
        "dim_vendor",
        "dim_payment_type",
        "dim_rate_code",
    }
    assert set(dims.keys()) == expected_dims

    for fk in fact["foreign_keys"]:
        assert fk["column"] in fact_col_set, (
            f"FK column missing in fact_trips: {fk['column']}"
        )
        ref_table = fk["references_table"]
        assert ref_table in dims, f"FK targets unknown dimension: {ref_table}"
        assert dims[ref_table]["primary_key"] == fk["references_column"]
        dim_cols = {col["name"] for col in dims[ref_table]["columns"]}
        assert fk["references_column"] in dim_cols

    silver_cols = {col["name"] for col in silver["tables"]["trips_clean"]["columns"]}
    hash_inputs = set(fact["trip_id_hash"]["inputs"])
    assert hash_inputs.issubset(silver_cols), (
        f"trip_id hash inputs missing from Silver: {hash_inputs - silver_cols}"
    )
