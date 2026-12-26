"""Execute, refresh, reconcile, and maintain Athena Iceberg analytics marts."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
ATHENA_SQL_DIR = REPO_ROOT / "sql" / "athena"
ATHENA_DDL_DIR = ATHENA_SQL_DIR / "ddl"

MART_NAMES: tuple[str, ...] = (
    "mart_daily_kpi",
    "mart_hourly_demand",
    "mart_payment_mix",
    "mart_rate_code_mix",
)

SILVER_MAINTENANCE_TABLES: tuple[str, ...] = (
    "trips_clean",
    "trips_rejected",
)

GOLD_MAINTENANCE_TABLES: tuple[str, ...] = (
    "fact_trips",
    *MART_NAMES,
)

_BATCH_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PLACEHOLDER_RE = re.compile(r"\$\{[A-Za-z0-9_]+\}")
_USD_PER_TB = 5.0
_BYTES_PER_TB = float(1024**4)


def _validate_identifier(value: str, *, label: str) -> str:
    if not _SQL_IDENT_RE.match(value):
        raise ValueError(f"Invalid SQL identifier for {label}: {value!r}")
    return value


def validate_batch_month(batch_month: str) -> str:
    """Validate YYYY-MM month format."""
    value = batch_month.strip()
    if not _BATCH_MONTH_RE.match(value):
        raise ValueError(f"Invalid batch month (expected YYYY-MM): {batch_month!r}")
    return value


def parse_batch_months(raw: str) -> list[str]:
    """Parse and validate a comma-separated list of YYYY-MM strings."""
    months: list[str] = []
    for part in raw.split(","):
        if not part.strip():
            continue
        month = validate_batch_month(part)
        if month not in months:
            months.append(month)
    if not months:
        raise ValueError("At least one valid YYYY-MM month is required")
    return months


def render_sql_template(
    path: Path,
    *,
    gold_database: str,
    data_lake_bucket: str | None = None,
) -> str:
    """Render ${gold_database} and optional ${data_lake_bucket} placeholders."""
    db = _validate_identifier(gold_database, label="gold_database")
    sql = path.read_text(encoding="utf-8").strip()
    sql = sql.replace("${gold_database}", db)
    if data_lake_bucket is not None:
        bucket = data_lake_bucket.strip()
        if not bucket:
            raise ValueError("data_lake_bucket must be non-empty")
        sql = sql.replace("${data_lake_bucket}", bucket)
    leftover = sorted(set(_PLACEHOLDER_RE.findall(sql)))
    if leftover:
        raise ValueError(f"Unresolved placeholders in {path.name}: {leftover}")
    return sql


def build_delete_month_sql(
    gold_database: str,
    mart_name: str,
    batch_month: str,
) -> str:
    """Build an idempotent partition DELETE statement for a single mart month."""
    db = _validate_identifier(gold_database, label="gold_database")
    if mart_name not in MART_NAMES:
        raise ValueError(f"Unsupported mart name: {mart_name!r}")
    month = validate_batch_month(batch_month)
    return f"DELETE FROM {db}.{mart_name} WHERE year_month = '{month}'"


def format_month_start_exec_param(batch_month: str) -> str:
    """Format YYYY-MM as a single-quoted Athena ExecutionParameters string literal."""
    month = validate_batch_month(batch_month)
    return f"'{month}-01'"


def estimate_athena_cost_usd(bytes_scanned: int) -> float:
    """Estimate Athena query cost at $5 per TiB scanned."""
    if bytes_scanned < 0:
        raise ValueError(f"bytes_scanned must be >= 0, got {bytes_scanned}")
    return round((bytes_scanned / _BYTES_PER_TB) * _USD_PER_TB, 8)


def _resolve_bucket_from_glue(glue_client: Any, gold_database: str) -> str:
    resp = glue_client.get_database(Name=gold_database)
    uri = str(resp["Database"].get("LocationUri", ""))
    if not uri.startswith("s3://"):
        raise ValueError(
            f"Could not infer bucket from Glue database {gold_database!r} URI: {uri!r}"
        )
    return uri[len("s3://") :].split("/", 1)[0]


def _run_athena_query(
    athena_client: Any,
    *,
    name: str,
    query: str,
    workgroup: str,
    database: str,
    execution_parameters: list[str] | None = None,
    poll_interval_s: float = 2.0,
    timeout_s: float = 600.0,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "QueryString": query,
        "WorkGroup": workgroup,
        "QueryExecutionContext": {"Database": database},
    }
    if execution_parameters:
        kwargs["ExecutionParameters"] = execution_parameters

    started = time.monotonic()
    qid = athena_client.start_query_execution(**kwargs)["QueryExecutionId"]

    deadline = started + timeout_s
    execution: dict[str, Any] = {}
    state = "QUEUED"
    while time.monotonic() < deadline:
        execution = athena_client.get_query_execution(QueryExecutionId=qid)[
            "QueryExecution"
        ]
        state = execution["Status"]["State"]
        if state in {"SUCCEEDED", "FAILED", "CANCELLED"}:
            break
        time.sleep(poll_interval_s)
    else:
        athena_client.stop_query_execution(QueryExecutionId=qid)
        raise TimeoutError(
            f"Athena query {name!r} ({qid}) timed out after {timeout_s}s"
        )

    stats = execution.get("Statistics", {})
    bytes_scanned = int(stats.get("DataScannedInBytes", 0))
    engine_ms = int(stats.get("EngineExecutionTimeInMillis", 0))
    wall_ms = int((time.monotonic() - started) * 1000)
    cost_usd = estimate_athena_cost_usd(bytes_scanned)

    record = {
        "name": name,
        "query_execution_id": qid,
        "state": state,
        "engine_ms": engine_ms,
        "wall_ms": wall_ms,
        "bytes_scanned": bytes_scanned,
        "mb_scanned": round(bytes_scanned / (1024**2), 3),
        "est_cost_usd": cost_usd,
    }
    if state != "SUCCEEDED":
        reason = execution.get("Status", {}).get("StateChangeReason", "unknown")
        raise RuntimeError(f"Athena query {name!r} ({qid}) {state}: {reason}")

    print(
        f"[OK] {name}: state={state} qid={qid} "
        f"engine={engine_ms / 1000:.2f}s wall={wall_ms / 1000:.2f}s "
        f"scanned={record['mb_scanned']:.2f} MiB est=${cost_usd:.6f}"
    )
    return record


def _fetch_all_rows(
    athena_client: Any, query_execution_id: str
) -> list[dict[str, str]]:
    paginator = athena_client.get_paginator("get_query_results")
    headers: list[str] | None = None
    rows: list[dict[str, str]] = []
    for page in paginator.paginate(QueryExecutionId=query_execution_id):
        result_rows = page["ResultSet"]["Rows"]
        for row in result_rows:
            values = [col.get("VarCharValue", "") for col in row.get("Data", [])]
            if headers is None:
                headers = values
                continue
            rows.append(dict(zip(headers, values, strict=False)))
    return rows


def _reconcile_marts(
    athena_client: Any,
    *,
    workgroup: str,
    gold_database: str,
    metrics: list[dict[str, Any]],
) -> bool:
    db = _validate_identifier(gold_database, label="gold_database")
    fact_query = (
        f"SELECT date_format(pickup_datetime, '%Y-%m') AS year_month, "
        f"COUNT(*) AS trip_count, "
        f"CAST(SUM(total_amount) AS decimal(18, 2)) AS total_revenue "
        f"FROM {db}.fact_trips "
        f"GROUP BY 1 ORDER BY 1"
    )
    fact_rec = _run_athena_query(
        athena_client,
        name="reconcile:fact_trips",
        query=fact_query,
        workgroup=workgroup,
        database=db,
    )
    metrics.append(fact_rec)
    fact_rows = {
        r["year_month"]: (int(r["trip_count"]), Decimal(r["total_revenue"]))
        for r in _fetch_all_rows(athena_client, fact_rec["query_execution_id"])
    }

    all_ok = True
    tolerance = Decimal("0.01")
    for mart in MART_NAMES:
        mart_query = (
            f"SELECT year_month, "
            f"SUM(trip_count) AS trip_count, "
            f"CAST(SUM(total_revenue_amount) AS decimal(18, 2)) AS total_revenue "
            f"FROM {db}.{mart} "
            f"GROUP BY 1 ORDER BY 1"
        )
        mart_rec = _run_athena_query(
            athena_client,
            name=f"reconcile:{mart}",
            query=mart_query,
            workgroup=workgroup,
            database=db,
        )
        metrics.append(mart_rec)
        mart_rows = {
            r["year_month"]: (int(r["trip_count"]), Decimal(r["total_revenue"]))
            for r in _fetch_all_rows(athena_client, mart_rec["query_execution_id"])
        }

        months = sorted(set(fact_rows) | set(mart_rows))
        for ym in months:
            f_cnt, f_rev = fact_rows.get(ym, (0, Decimal("0.00")))
            m_cnt, m_rev = mart_rows.get(ym, (0, Decimal("0.00")))
            cnt_diff = m_cnt - f_cnt
            rev_diff = abs(m_rev - f_rev)
            ok = cnt_diff == 0 and rev_diff <= tolerance
            if not ok:
                all_ok = False
            status = "PASS" if ok else "FAIL"
            print(
                f"  [{status}] {mart} {ym}: rows={m_cnt}/{f_cnt} (diff={cnt_diff}) "
                f"rev=${m_rev}/${f_rev} (diff=${rev_diff:.2f})"
            )

    return all_ok


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bootstrap, refresh, reconcile, and maintain Athena Iceberg marts."
    )
    parser.add_argument("--workgroup", default="taxi-dev-bi")
    parser.add_argument("--gold-database", default="taxi_gold")
    parser.add_argument("--silver-database", default="taxi_silver")
    parser.add_argument("--bucket", default=None)
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="Create/replace vw_trip_enriched and all 4 Iceberg mart tables.",
    )
    parser.add_argument(
        "--months",
        default=None,
        help="Comma-separated YYYY-MM months to refresh (e.g. 2015-01,2016-01).",
    )
    parser.add_argument(
        "--reconcile",
        action="store_true",
        help="Reconcile row counts and revenue of all marts against fact_trips.",
    )
    parser.add_argument(
        "--maintain",
        action="store_true",
        help="Run OPTIMIZE BIN_PACK and VACUUM on Silver and Gold Iceberg tables.",
    )
    parser.add_argument(
        "--metrics-out",
        type=Path,
        default=None,
        help="Optional path to write query execution metrics JSON.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not any((args.bootstrap, args.months, args.reconcile, args.maintain)):
        parser.error(
            "Specify at least one of --bootstrap, --months, --reconcile, --maintain"
        )

    import boto3

    athena = boto3.client("athena", region_name=args.region)
    metrics: list[dict[str, Any]] = []

    if args.bootstrap:
        bucket = args.bucket
        if not bucket:
            glue = boto3.client("glue", region_name=args.region)
            bucket = _resolve_bucket_from_glue(glue, args.gold_database)

        view_sql = render_sql_template(
            ATHENA_SQL_DIR / "vw_trip_enriched.sql",
            gold_database=args.gold_database,
        )
        metrics.append(
            _run_athena_query(
                athena,
                name="bootstrap:vw_trip_enriched",
                query=view_sql,
                workgroup=args.workgroup,
                database=args.gold_database,
            )
        )
        for mart in MART_NAMES:
            ddl_sql = render_sql_template(
                ATHENA_DDL_DIR / f"{mart}.sql",
                gold_database=args.gold_database,
                data_lake_bucket=bucket,
            )
            metrics.append(
                _run_athena_query(
                    athena,
                    name=f"bootstrap:{mart}",
                    query=ddl_sql,
                    workgroup=args.workgroup,
                    database=args.gold_database,
                )
            )

    if args.months:
        months = parse_batch_months(args.months)
        for ym in months:
            param = format_month_start_exec_param(ym)
            for mart in MART_NAMES:
                delete_sql = build_delete_month_sql(args.gold_database, mart, ym)
                metrics.append(
                    _run_athena_query(
                        athena,
                        name=f"delete:{mart}:{ym}",
                        query=delete_sql,
                        workgroup=args.workgroup,
                        database=args.gold_database,
                    )
                )
                insert_sql = render_sql_template(
                    ATHENA_SQL_DIR / f"{mart}.sql",
                    gold_database=args.gold_database,
                )
                metrics.append(
                    _run_athena_query(
                        athena,
                        name=f"insert:{mart}:{ym}",
                        query=insert_sql,
                        workgroup=args.workgroup,
                        database=args.gold_database,
                        execution_parameters=[param, param],
                    )
                )

    exit_code = 0
    if args.reconcile:
        ok = _reconcile_marts(
            athena,
            workgroup=args.workgroup,
            gold_database=args.gold_database,
            metrics=metrics,
        )
        if not ok:
            print("ERROR: One or more marts failed reconciliation.", file=sys.stderr)
            exit_code = 1

    if args.maintain:
        silver_db = _validate_identifier(args.silver_database, label="silver_database")
        gold_db = _validate_identifier(args.gold_database, label="gold_database")
        tables = [f"{silver_db}.{t}" for t in SILVER_MAINTENANCE_TABLES] + [
            f"{gold_db}.{t}" for t in GOLD_MAINTENANCE_TABLES
        ]
        for fq_table in tables:
            metrics.append(
                _run_athena_query(
                    athena,
                    name=f"optimize:{fq_table}",
                    query=f"OPTIMIZE {fq_table} REWRITE DATA USING BIN_PACK",
                    workgroup=args.workgroup,
                    database=gold_db,
                )
            )
            metrics.append(
                _run_athena_query(
                    athena,
                    name=f"vacuum:{fq_table}",
                    query=f"VACUUM {fq_table}",
                    workgroup=args.workgroup,
                    database=gold_db,
                )
            )

    total_bytes = sum(int(m["bytes_scanned"]) for m in metrics)
    total_cost = estimate_athena_cost_usd(total_bytes)
    print(
        f"SUMMARY: {len(metrics)} queries executed, "
        f"{total_bytes / (1024**2):.2f} MiB scanned, est=${total_cost:.6f}"
    )

    if args.metrics_out is not None:
        args.metrics_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "workgroup": args.workgroup,
            "total_queries": len(metrics),
            "total_bytes_scanned": total_bytes,
            "total_est_cost_usd": total_cost,
            "queries": metrics,
        }
        args.metrics_out.write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
