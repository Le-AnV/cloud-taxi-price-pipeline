"""Bronze-to-Silver reader, transforms, validation, Iceberg writers, and job."""

from __future__ import annotations

from taxi_etl.bronze_to_silver.dq_report import (
    build_dq_report_payload,
    parse_s3_uri,
    resolve_dq_report_path,
    write_dq_report,
)
from taxi_etl.bronze_to_silver.iceberg import (
    build_create_clean_table_sql,
    build_create_rejected_table_sql,
    build_delete_rejected_sql,
    build_merge_clean_sql,
    ensure_silver_tables,
    merge_trips_clean,
    qualify_table_name,
    validate_sql_identifier,
    write_trips_rejected,
)
from taxi_etl.bronze_to_silver.job import main, run_bronze_to_silver
from taxi_etl.bronze_to_silver.reader import (
    read_bronze_csv,
    validate_bronze_input_path,
)
from taxi_etl.bronze_to_silver.transforms import (
    add_lineage_columns,
    normalize_bronze_header_aliases,
    prepare_bronze_for_silver,
    standardize_bronze_columns,
    validate_bronze_columns,
)
from taxi_etl.bronze_to_silver.validation import (
    BatchDQMetrics,
    SilverSplitResult,
    compute_dq_metrics,
    deduplicate_valid_rows,
    evaluate_validity_rules,
    split_clean_and_rejected,
)

__all__ = [
    "BatchDQMetrics",
    "SilverSplitResult",
    "add_lineage_columns",
    "build_create_clean_table_sql",
    "build_create_rejected_table_sql",
    "build_delete_rejected_sql",
    "build_dq_report_payload",
    "build_merge_clean_sql",
    "compute_dq_metrics",
    "deduplicate_valid_rows",
    "ensure_silver_tables",
    "evaluate_validity_rules",
    "main",
    "merge_trips_clean",
    "normalize_bronze_header_aliases",
    "parse_s3_uri",
    "prepare_bronze_for_silver",
    "qualify_table_name",
    "read_bronze_csv",
    "resolve_dq_report_path",
    "run_bronze_to_silver",
    "split_clean_and_rejected",
    "standardize_bronze_columns",
    "validate_bronze_columns",
    "validate_bronze_input_path",
    "validate_sql_identifier",
    "write_dq_report",
    "write_trips_rejected",
]
