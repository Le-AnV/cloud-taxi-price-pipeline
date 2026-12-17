"""Explicit-schema Bronze CSV reader aligned with the Bronze data contract."""

from __future__ import annotations

from typing import TYPE_CHECKING

from taxi_etl.common.contracts import BronzeContract, load_bronze_contract
from taxi_etl.common.schemas import build_bronze_schema

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession


def validate_bronze_input_path(
    input_path: str,
    contract: BronzeContract | None = None,
    *,
    validate_key: bool = False,
) -> None:
    """Validate that a Bronze input path is a non-empty CSV path (and optional key)."""
    if not isinstance(input_path, str) or not input_path.strip():
        raise ValueError("input_path must be a non-empty string")

    normalized = input_path.strip()
    if not normalized.lower().endswith(".csv"):
        raise ValueError(
            f"Unsupported Bronze input format (expected .csv): {input_path!r}"
        )

    if validate_key:
        bronze = contract or load_bronze_contract()
        if not bronze.validate_s3_key(normalized):
            raise ValueError(
                f"Bronze input path does not match contract S3 key pattern "
                f"({bronze.s3_key_pattern}): {input_path!r}"
            )


def read_bronze_csv(
    spark: SparkSession,
    input_path: str,
    contract: BronzeContract | None = None,
    *,
    validate_key: bool = False,
) -> DataFrame:
    """Read a raw Bronze CSV file using the explicit 19-column contract schema."""
    bronze = contract or load_bronze_contract()
    validate_bronze_input_path(input_path, contract=bronze, validate_key=validate_key)
    schema = build_bronze_schema(bronze)
    return spark.read.csv(
        path=input_path.strip(),
        schema=schema,
        header=bronze.header,
        sep=bronze.delimiter,
        encoding=bronze.encoding,
        mode="PERMISSIVE",
    )
