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


def _parse_bool_arg(raw: str | bool) -> bool:
    """Parse boolean CLI or AWS Glue string arguments (e.g. 'true'/'false')."""
    if isinstance(raw, bool):
        return raw
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(f"Invalid boolean argument value: {raw!r}")


@dataclass(frozen=True)
class BronzeToSilverConfig:
    """Runtime configuration for the Bronze-to-Silver ETL job."""

    input_path: str
    catalog_name: str = "glue_catalog"
    silver_database: str = "taxi_silver"
    clean_table: str = "trips_clean"
    rejected_table: str = "trips_rejected"
    batch_id: str = field(default_factory=generate_batch_id)
    job_name: str = "taxi-bronze-to-silver"
    job_run_id: str | None = None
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
            ("job_name", self.job_name),
        )
        for field_name, value in required_fields:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")
        if self.job_run_id is not None and (
            not isinstance(self.job_run_id, str) or not self.job_run_id.strip()
        ):
            raise ValueError("job_run_id must be a non-empty string when provided")

    @property
    def resolved_job_run_id(self) -> str:
        """Return explicit job_run_id or fall back to batch_id for local runs."""
        return self.job_run_id if self.job_run_id is not None else self.batch_id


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
        "--JOB_NAME",
        "--job-name",
        dest="job_name",
        default="taxi-bronze-to-silver",
        help="AWS Glue JOB_NAME (recorded in DQ reports and Spark app name).",
    )
    parser.add_argument(
        "--JOB_RUN_ID",
        "--job-run-id",
        dest="job_run_id",
        default=None,
        help="AWS Glue JOB_RUN_ID (recorded in DQ reports and fallback for batch_id).",
    )
    parser.add_argument(
        "--DQ_REPORT_PATH",
        "--dq-report-path",
        dest="dq_report_path",
        default=None,
        help="Optional output path or prefix (ending in '/') for the DQ report JSON.",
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
        nargs="?",
        const="true",
        default="false",
        help="Enforce Bronze S3 key regex validation (flag or true/false).",
    )

    namespace, _ = parser.parse_known_args(argv)
    resolved_batch_id = (
        namespace.batch_id
        if namespace.batch_id is not None
        else (namespace.job_run_id or generate_batch_id())
    )
    resolved_job_run_id = (
        namespace.job_run_id.strip() if namespace.job_run_id is not None else None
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
        job_name=namespace.job_name.strip(),
        job_run_id=resolved_job_run_id,
        dq_report_path=(
            namespace.dq_report_path.strip()
            if namespace.dq_report_path is not None
            else None
        ),
        contracts_dir=contracts_dir,
        validate_bronze_key=_parse_bool_arg(namespace.validate_bronze_key),
    )


@dataclass(frozen=True)
class SilverToGoldConfig:
    """Runtime configuration for the Silver-to-Gold Star Schema v2 ETL job."""

    catalog_name: str = "glue_catalog"
    silver_database: str = "taxi_silver"
    silver_clean_table: str = "trips_clean"
    gold_database: str = "taxi_gold"
    fact_table: str = "fact_trips"
    seeds_path: str | None = None
    batch_months: tuple[str, ...] = ()
    batch_id: str = field(default_factory=generate_batch_id)
    job_name: str = "taxi-silver-to-gold"
    job_run_id: str | None = None
    contracts_dir: Path | None = None
    reconciliation_report_path: str | None = None

    def __post_init__(self) -> None:
        required_fields = (
            ("catalog_name", self.catalog_name),
            ("silver_database", self.silver_database),
            ("silver_clean_table", self.silver_clean_table),
            ("gold_database", self.gold_database),
            ("fact_table", self.fact_table),
            ("batch_id", self.batch_id),
            ("job_name", self.job_name),
        )
        for field_name, value in required_fields:
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")
        if self.job_run_id is not None and (
            not isinstance(self.job_run_id, str) or not self.job_run_id.strip()
        ):
            raise ValueError("job_run_id must be a non-empty string when provided")

    @property
    def resolved_job_run_id(self) -> str:
        """Return explicit job_run_id or fall back to batch_id for local runs."""
        return self.job_run_id if self.job_run_id is not None else self.batch_id


def parse_silver_to_gold_args(
    argv: Sequence[str] | None = None,
) -> SilverToGoldConfig:
    """Parse CLI or AWS Glue job arguments into a SilverToGoldConfig."""
    parser = argparse.ArgumentParser(
        description="Silver-to-Gold Star Schema v2 NYC Yellow Taxi ETL job",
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
        help="Source Silver Glue Catalog database name.",
    )
    parser.add_argument(
        "--SILVER_CLEAN_TABLE",
        "--silver-clean-table",
        dest="silver_clean_table",
        default="trips_clean",
        help="Source Silver clean table name.",
    )
    parser.add_argument(
        "--GOLD_DATABASE",
        "--gold-database",
        dest="gold_database",
        default="taxi_gold",
        help="Target Gold Glue Catalog database name.",
    )
    parser.add_argument(
        "--FACT_TABLE",
        "--fact-table",
        dest="fact_table",
        default="fact_trips",
        help="Target Gold fact table name.",
    )
    parser.add_argument(
        "--SEEDS_PATH",
        "--seeds-path",
        dest="seeds_path",
        default=None,
        help="S3 prefix or local directory containing static dimension seed CSVs.",
    )
    parser.add_argument(
        "--BATCH_MONTHS",
        "--batch-months",
        dest="batch_months",
        default=None,
        help="Optional comma-separated YYYY-MM pickup months for incremental loads.",
    )
    parser.add_argument(
        "--BATCH_ID",
        "--batch-id",
        dest="batch_id",
        default=None,
        help="Explicit batch identifier (defaults to JOB_RUN_ID or generated ID).",
    )
    parser.add_argument(
        "--JOB_NAME",
        "--job-name",
        dest="job_name",
        default="taxi-silver-to-gold",
        help="AWS Glue JOB_NAME (recorded in logs and reconciliation report).",
    )
    parser.add_argument(
        "--JOB_RUN_ID",
        "--job-run-id",
        dest="job_run_id",
        default=None,
        help="AWS Glue JOB_RUN_ID fallback when --BATCH_ID is not supplied.",
    )
    parser.add_argument(
        "--CONTRACTS_DIR",
        "--contracts-dir",
        dest="contracts_dir",
        default=None,
        help="Optional override directory containing YAML contracts.",
    )
    parser.add_argument(
        "--RECONCILIATION_REPORT_PATH",
        "--reconciliation-report-path",
        dest="reconciliation_report_path",
        default=None,
        help="Optional output path or prefix ('/') for reconciliation report JSON.",
    )

    namespace, _ = parser.parse_known_args(argv)
    resolved_batch_id = (
        namespace.batch_id
        if namespace.batch_id is not None
        else (namespace.job_run_id or generate_batch_id())
    )
    resolved_job_run_id = (
        namespace.job_run_id.strip() if namespace.job_run_id is not None else None
    )
    raw_months = namespace.batch_months
    months = (
        tuple(m.strip() for m in raw_months.split(",") if m.strip())
        if raw_months
        else ()
    )
    contracts_dir = (
        Path(namespace.contracts_dir) if namespace.contracts_dir is not None else None
    )

    return SilverToGoldConfig(
        catalog_name=namespace.catalog_name.strip(),
        silver_database=namespace.silver_database.strip(),
        silver_clean_table=namespace.silver_clean_table.strip(),
        gold_database=namespace.gold_database.strip(),
        fact_table=namespace.fact_table.strip(),
        seeds_path=(
            namespace.seeds_path.strip() if namespace.seeds_path is not None else None
        ),
        batch_months=months,
        batch_id=resolved_batch_id.strip(),
        job_name=namespace.job_name.strip(),
        job_run_id=resolved_job_run_id,
        contracts_dir=contracts_dir,
        reconciliation_report_path=(
            namespace.reconciliation_report_path.strip()
            if namespace.reconciliation_report_path is not None
            else None
        ),
    )
