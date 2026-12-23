"""Post-load RI & financial reconciliation assertions for Gold Star Schema v2."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from taxi_etl.bronze_to_silver.dq_report import (
    resolve_dq_report_path,
    write_dq_report,
)
from taxi_etl.common.contracts import GoldContract, load_gold_contract
from taxi_etl.common.iceberg_sql import qualify_table_name

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession


@dataclass(frozen=True)
class GoldReconciliationReport:
    """Structured result of post-load RI and financial reconciliation checks."""

    batch_id: str
    job_name: str
    job_run_id: str
    batch_months: list[str]
    silver_row_count: int
    gold_row_count: int
    row_count_matches: bool
    silver_total_amount: float
    gold_total_amount: float
    total_amount_diff: float
    total_amount_matches: bool
    orphan_fk_counts: dict[str, int]
    passed: bool
    generated_at: str

    def to_dict(self) -> dict[str, Any]:
        """Convert report to a JSON-serializable dictionary."""
        return asdict(self)


def _format_utc_timestamp(ts: datetime | None = None) -> str:
    resolved = ts or datetime.now(UTC)
    utc_ts = (
        resolved.astimezone(UTC)
        if resolved.tzinfo is not None
        else resolved.replace(tzinfo=UTC)
    )
    return utc_ts.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def evaluate_reconciliation(
    *,
    batch_id: str,
    job_name: str,
    job_run_id: str,
    batch_months: list[str],
    silver_row_count: int,
    gold_row_count: int,
    silver_total_amount: float,
    gold_total_amount: float,
    orphan_fk_counts: Mapping[str, int],
    amount_tolerance: float = 0.01,
    generated_at: datetime | None = None,
) -> GoldReconciliationReport:
    """Pure-Python evaluation of Gold post-load RI and reconciliation invariants."""
    if silver_row_count < 0 or gold_row_count < 0:
        raise ValueError("Row counts must be >= 0")
    if amount_tolerance < 0:
        raise ValueError("amount_tolerance must be >= 0")

    normalized_orphans = {str(k): int(v) for k, v in sorted(orphan_fk_counts.items())}
    for fk_col, count in normalized_orphans.items():
        if count < 0:
            raise ValueError(f"Orphan count for {fk_col!r} must be >= 0, got {count}")

    row_count_matches = silver_row_count == gold_row_count
    total_amount_diff = round(abs(gold_total_amount - silver_total_amount), 6)
    total_amount_matches = total_amount_diff <= amount_tolerance
    zero_orphans = all(count == 0 for count in normalized_orphans.values())
    passed = row_count_matches and total_amount_matches and zero_orphans

    return GoldReconciliationReport(
        batch_id=batch_id,
        job_name=job_name,
        job_run_id=job_run_id,
        batch_months=list(batch_months),
        silver_row_count=int(silver_row_count),
        gold_row_count=int(gold_row_count),
        row_count_matches=row_count_matches,
        silver_total_amount=round(float(silver_total_amount), 4),
        gold_total_amount=round(float(gold_total_amount), 4),
        total_amount_diff=total_amount_diff,
        total_amount_matches=total_amount_matches,
        orphan_fk_counts=normalized_orphans,
        passed=passed,
        generated_at=_format_utc_timestamp(generated_at),
    )


def count_orphan_foreign_keys(
    spark: SparkSession,
    fact_df: DataFrame,
    dim_tables: Mapping[str, str],
    contract: GoldContract | None = None,
) -> dict[str, int]:
    """Count rows in fact_df whose FK value has no matching PK in its dimension."""
    import pyspark.sql.functions as F

    gold = contract or load_gold_contract()
    orphans: dict[str, int] = {}
    for fk in gold.foreign_keys:
        dim_table_name = dim_tables[fk.references_table]
        dim_keys_df = (
            spark.table(dim_table_name)
            .select(F.col(fk.references_column).alias("_dim_pk"))
            .distinct()
        )
        fact_fk_df = fact_df.select(F.col(fk.column).alias("_fact_fk"))
        orphan_count = fact_fk_df.join(
            dim_keys_df,
            fact_fk_df["_fact_fk"] == dim_keys_df["_dim_pk"],
            how="left_anti",
        ).count()
        orphans[fk.column] = int(orphan_count)
    return orphans


def run_gold_reconciliation(
    spark: SparkSession,
    *,
    catalog_name: str,
    silver_database: str,
    silver_clean_table: str,
    gold_database: str,
    fact_table: str,
    dim_tables: Mapping[str, str],
    batch_months: list[str],
    batch_id: str,
    job_name: str,
    job_run_id: str,
    amount_tolerance: float = 0.01,
    report_path: str | None = None,
    generated_at: datetime | None = None,
    s3_client: Any | None = None,
    contract: GoldContract | None = None,
) -> GoldReconciliationReport:
    """Reconcile Silver trips_clean vs Gold fact_trips for the loaded batch months."""
    import pyspark.sql.functions as F

    from taxi_etl.silver_to_gold.fact import filter_silver_by_batch_months

    gold = contract or load_gold_contract()
    silver_full = qualify_table_name(catalog_name, silver_database, silver_clean_table)
    fact_full = qualify_table_name(catalog_name, gold_database, fact_table)

    silver_scope = filter_silver_by_batch_months(
        spark.table(silver_full),
        batch_months=batch_months,
    )
    gold_scope = filter_silver_by_batch_months(
        spark.table(fact_full),
        batch_months=batch_months,
    )

    # Sum in fixed-point DECIMAL(18, 2) to avoid IEEE 754 float64 partition-order drift
    # on multi-million-row batches (e.g. $0.015 drift over ~$187M for 2015-01).
    silver_agg = silver_scope.agg(
        F.count(F.lit(1)).alias("cnt"),
        F.coalesce(F.sum(F.col("total_amount").cast("decimal(18, 2)")), F.lit(0)).alias(
            "total_amt"
        ),
    ).collect()[0]
    gold_agg = gold_scope.agg(
        F.count(F.lit(1)).alias("cnt"),
        F.coalesce(F.sum(F.col("total_amount").cast("decimal(18, 2)")), F.lit(0)).alias(
            "total_amt"
        ),
    ).collect()[0]

    orphan_counts = count_orphan_foreign_keys(
        spark=spark,
        fact_df=gold_scope,
        dim_tables=dim_tables,
        contract=gold,
    )

    report = evaluate_reconciliation(
        batch_id=batch_id,
        job_name=job_name,
        job_run_id=job_run_id,
        batch_months=batch_months,
        silver_row_count=int(silver_agg["cnt"]),
        gold_row_count=int(gold_agg["cnt"]),
        silver_total_amount=float(silver_agg["total_amt"]),
        gold_total_amount=float(gold_agg["total_amt"]),
        orphan_fk_counts=orphan_counts,
        amount_tolerance=amount_tolerance,
        generated_at=generated_at,
    )

    if report_path is not None:
        resolved = resolve_dq_report_path(report_path, batch_id=batch_id)
        write_dq_report(report.to_dict(), resolved, s3_client=s3_client)

    return report


def format_reconciliation_failure(report: GoldReconciliationReport) -> str:
    """Render a concise error message for a failed Gold reconciliation report."""
    return "Gold reconciliation failed: " + json.dumps(report.to_dict(), sort_keys=True)
