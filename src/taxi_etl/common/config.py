"""Job configuration and CLI/Glue argument parsing without hard-coded buckets."""

from __future__ import annotations

import argparse
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path


def generate_batch_id(now: datetime | None = None) -> str:
    """Generate a unique UTC-stamped batch identifier."""
    ts = (now or datetime.now(UTC)).astimezone(UTC)
    return f"batch_{ts.strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"


@dataclass(frozen=True)
class BronzeToSilverConfig:
    """Runtime configuration for the Bronze-to-Silver ETL job."""

    input_path: str
    catalog_name: str = "glue_catalog"
    silver_database: str = "taxi_silver"
    clean_table: str = "trips_clean"
    rejected_table: str = "trips_rejected"
    batch_id: str = field(default_factory=generate_batch_id)
    dq_report_path: str | None = None
    contracts_dir: Path | None = None
    validate_bronze_key: bool = False

    def __post_init__(self) -> None:
        required_fields = (
            ("input_path", self.input_path),
            ("catalog_name", self.catalog_name),
            ("silver_database", self.silver_database),
            ("clean_table", self.clean_table),
            ("rejected_table", self.rejected_table),
            ("batch_id", self.batch_id),
        )
        for field_name, value in required_fields:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")


def parse_bronze_to_silver_args(
    argv: Sequence[str] | None = None,
) -> BronzeToSilverConfig:
    """Parse CLI or AWS Glue job arguments into a BronzeToSilverConfig.

    Uses ``parse_known_args`` so AWS Glue runtime flags (``--JOB_NAME``,
    ``--datalake-formats``, ``--enable-metrics``, etc.) are safely ignored.
    """
    parser = argparse.ArgumentParser(
        description="Bronze-to-Silver NYC Yellow Taxi ETL job",
    )
    parser.add_argument(
        "--INPUT_PATH",
        "--input-path",
        dest="input_path",
        required=True,
        help="Input Bronze CSV path (S3 URI or local path).",
    )
    parser.add_argument(
        "--CATALOG_NAME",
        "--catalog-name",
        dest="catalog_name",
        default="glue_catalog",
        help="Iceberg Spark catalog name (default: glue_catalog).",
    )
    parser.add_argument(
        "--SILVER_DATABASE",
        "--silver-database",
        dest="silver_database",
        default="taxi_silver",
        help="Target Silver Glue Catalog database name.",
    )
    parser.add_argument(
        "--CLEAN_TABLE",
        "--clean-table",
        dest="clean_table",
        default="trips_clean",
        help="Target Silver clean table name.",
    )
    parser.add_argument(
        "--REJECTED_TABLE",
        "--rejected-table",
        dest="rejected_table",
        default="trips_rejected",
        help="Target Silver rejected/quarantine table name.",
    )
    parser.add_argument(
        "--BATCH_ID",
        "--batch-id",
        dest="batch_id",
        default=None,
        help="Explicit batch identifier (defaults to JOB_RUN_ID or generated ID).",
    )
    parser.add_argument(
        "--JOB_RUN_ID",
        dest="job_run_id",
        default=None,
        help="AWS Glue JOB_RUN_ID fallback when --BATCH_ID is not supplied.",
    )
    parser.add_argument(
        "--DQ_REPORT_PATH",
        "--dq-report-path",
        dest="dq_report_path",
        default=None,
        help="Optional output path for the DQ report JSON.",
    )
    parser.add_argument(
        "--CONTRACTS_DIR",
        "--contracts-dir",
        dest="contracts_dir",
        default=None,
        help="Optional override directory containing YAML contracts.",
    )
    parser.add_argument(
        "--VALIDATE_BRONZE_KEY",
        "--validate-bronze-key",
        dest="validate_bronze_key",
        action="store_true",
        help="Enforce Bronze S3 key regex validation on input_path.",
    )

    namespace, _ = parser.parse_known_args(argv)
    resolved_batch_id = (
        namespace.batch_id
        if namespace.batch_id is not None
        else (namespace.job_run_id or generate_batch_id())
    )
    contracts_dir = (
        Path(namespace.contracts_dir) if namespace.contracts_dir is not None else None
    )

    return BronzeToSilverConfig(
        input_path=namespace.input_path.strip(),
        catalog_name=namespace.catalog_name.strip(),
        silver_database=namespace.silver_database.strip(),
        clean_table=namespace.clean_table.strip(),
        rejected_table=namespace.rejected_table.strip(),
        batch_id=resolved_batch_id.strip(),
        dq_report_path=(
            namespace.dq_report_path.strip()
            if namespace.dq_report_path is not None
            else None
        ),
        contracts_dir=contracts_dir,
        validate_bronze_key=bool(namespace.validate_bronze_key),
    )
