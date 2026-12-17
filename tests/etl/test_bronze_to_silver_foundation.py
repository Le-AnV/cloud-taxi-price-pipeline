"""Unit tests for the Phase 2 Task 1 taxi_etl package foundation."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

from taxi_etl.bronze_to_silver.reader import validate_bronze_input_path
from taxi_etl.bronze_to_silver.transforms import (
    add_lineage_columns,
    normalize_bronze_header_aliases,
    validate_bronze_columns,
)
from taxi_etl.common.config import (
    BronzeToSilverConfig,
    parse_bronze_to_silver_args,
)
from taxi_etl.common.contracts import (
    load_bronze_contract,
    load_silver_contract,
)
from taxi_etl.common.schemas import (
    bronze_column_names,
    silver_clean_column_names,
    silver_rejected_column_names,
)


class _FakeDataFrame:
    """Minimal DataFrame stub for pure-Python transform unit tests."""

    def __init__(self, columns: list[str]) -> None:
        self.columns = list(columns)
        self.renames: list[tuple[str, str]] = []

    def withColumnRenamed(self, existing: str, new: str) -> _FakeDataFrame:
        updated = [new if col == existing else col for col in self.columns]
        clone = _FakeDataFrame(updated)
        clone.renames = [*self.renames, (existing, new)]
        return clone


def test_all_taxi_etl_modules_import_without_glue_or_spark() -> None:
    module_names = (
        "taxi_etl",
        "taxi_etl.common",
        "taxi_etl.common.config",
        "taxi_etl.common.contracts",
        "taxi_etl.common.schemas",
        "taxi_etl.common.spark",
        "taxi_etl.bronze_to_silver",
        "taxi_etl.bronze_to_silver.reader",
        "taxi_etl.bronze_to_silver.transforms",
        "taxi_etl.bronze_to_silver.job",
    )
    for module_name in module_names:
        mod = importlib.import_module(module_name)
        assert mod is not None

    assert "awsglue" not in sys.modules
    assert "pyspark" not in sys.modules


def test_load_bronze_and_silver_contracts() -> None:
    bronze = load_bronze_contract()
    silver = load_silver_contract()

    assert bronze.contract_id == "bronze.yellow_tripdata"
    assert bronze.fmt == "csv"
    assert bronze.header is True
    assert len(bronze.columns) == 19
    assert bronze.alias_to_canonical() == {"RatecodeID": "RateCodeID"}

    valid_key = "bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv"
    assert bronze.validate_s3_key(valid_key) is True
    assert bronze.validate_s3_key(f"s3://example-lake-bucket/{valid_key}") is True
    assert (
        bronze.validate_s3_key(
            "s3://example-lake-bucket/bronze/yellow_tripdata/year=2017/month=01/yellow_tripdata_2017-01.csv"
        )
        is False
    )
    assert (
        bronze.validate_s3_key(
            "bronze/yellow_tripdata/year=2016/month=13/yellow_tripdata_2016-13.csv"
        )
        is False
    )
    assert (
        bronze.validate_s3_key(
            "bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.parquet"
        )
        is False
    )

    assert silver.contract_id == "silver.trips"
    assert silver.table_format == "iceberg"
    assert silver.database == "taxi_silver"
    assert len(silver.clean_columns) == 22
    assert tuple(c.name for c in silver.lineage_columns()) == (
        "batch_id",
        "source_file",
        "ingested_at",
    )
    assert len(silver.rejected_additional_columns) == 1
    assert silver.rejected_additional_columns[0].name == "reject_reason"


def test_schema_column_names_match_contracts() -> None:
    bronze_cols = bronze_column_names()
    silver_clean_cols = silver_clean_column_names()
    silver_rejected_cols = silver_rejected_column_names()

    assert len(bronze_cols) == 19
    assert bronze_cols[0] == "VendorID"
    assert bronze_cols[-1] == "total_amount"

    assert len(silver_clean_cols) == 22
    assert silver_clean_cols[-3:] == ("batch_id", "source_file", "ingested_at")

    assert len(silver_rejected_cols) == 23
    assert silver_rejected_cols[:-1] == silver_clean_cols
    assert silver_rejected_cols[-1] == "reject_reason"


def test_parse_bronze_to_silver_args_glue_and_cli_modes(tmp_path: Path) -> None:
    glue_cfg = parse_bronze_to_silver_args(
        [
            "--JOB_NAME",
            "bronze_to_silver",
            "--datalake-formats",
            "iceberg",
            "--INPUT_PATH",
            "s3://dev-lake/bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv",
            "--JOB_RUN_ID",
            "jr_abc123",
        ]
    )
    assert (
        glue_cfg.input_path
        == "s3://dev-lake/bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv"
    )
    assert glue_cfg.silver_database == "taxi_silver"
    assert glue_cfg.clean_table == "trips_clean"
    assert glue_cfg.rejected_table == "trips_rejected"
    assert glue_cfg.batch_id == "jr_abc123"
    assert glue_cfg.validate_bronze_key is False

    cli_cfg = parse_bronze_to_silver_args(
        [
            "--input-path",
            str(tmp_path / "sample.csv"),
            "--silver-database",
            "taxi_silver_dev",
            "--batch-id",
            "batch-001",
            "--contracts-dir",
            str(tmp_path),
            "--validate-bronze-key",
        ]
    )
    assert cli_cfg.silver_database == "taxi_silver_dev"
    assert cli_cfg.batch_id == "batch-001"
    assert cli_cfg.contracts_dir == tmp_path
    assert cli_cfg.validate_bronze_key is True

    auto_batch_cfg = parse_bronze_to_silver_args(
        ["--input-path", "data/yellow_tripdata_2016-02.csv"]
    )
    assert auto_batch_cfg.batch_id.startswith("batch_")

    with pytest.raises(ValueError, match="input_path"):
        BronzeToSilverConfig(input_path="   ")

    with pytest.raises(ValueError, match="batch_id"):
        BronzeToSilverConfig(input_path="sample.csv", batch_id="")

    # Confirm no hard-coded S3 bucket exists in default field values
    default_values = (
        auto_batch_cfg.silver_database,
        auto_batch_cfg.clean_table,
        auto_batch_cfg.rejected_table,
        auto_batch_cfg.dq_report_path or "",
    )
    assert all("s3://" not in value for value in default_values)


def test_validate_bronze_input_path_and_columns() -> None:
    validate_bronze_input_path("local/sample.csv")
    validate_bronze_input_path(
        "s3://any-bucket/bronze/yellow_tripdata/year=2016/month=01/yellow_tripdata_2016-01.csv",
        validate_key=True,
    )

    with pytest.raises(ValueError, match="non-empty"):
        validate_bronze_input_path("   ")

    with pytest.raises(ValueError, match=r"\.csv"):
        validate_bronze_input_path("s3://any-bucket/bronze/sample.parquet")

    with pytest.raises(ValueError, match="S3 key pattern"):
        validate_bronze_input_path(
            "s3://any-bucket/bronze/wrong_prefix/sample.csv",
            validate_key=True,
        )

    canonical_cols = bronze_column_names()
    validate_bronze_columns(canonical_cols)

    with pytest.raises(ValueError, match="VendorID"):
        validate_bronze_columns(canonical_cols[1:])


def test_normalize_header_aliases_and_empty_batch_id_guard() -> None:
    canonical_cols = list(bronze_column_names())
    aliased_cols = [
        "RatecodeID" if col == "RateCodeID" else col for col in canonical_cols
    ]

    aliased_df = _FakeDataFrame(aliased_cols)
    normalized_df = normalize_bronze_header_aliases(aliased_df)  # type: ignore[arg-type]
    assert "RateCodeID" in normalized_df.columns
    assert "RatecodeID" not in normalized_df.columns
    assert normalized_df.renames == [("RatecodeID", "RateCodeID")]

    already_canonical = _FakeDataFrame(canonical_cols)
    unchanged = normalize_bronze_header_aliases(already_canonical)  # type: ignore[arg-type]
    assert unchanged is already_canonical
    assert unchanged.renames == []

    with pytest.raises(ValueError, match="batch_id"):
        add_lineage_columns(already_canonical, batch_id="   ")  # type: ignore[arg-type]
