"""Run monthly PSI drift report across 9 features via Athena or local Pandas."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_athena_marts import (  # noqa: E402
    _fetch_all_rows,
    _run_athena_query,
    _validate_identifier,
    estimate_athena_cost_usd,
    validate_batch_month,
)

PSI_SQL_PATH = REPO_ROOT / "sql" / "athena" / "monthly_psi_drift.sql"

NUMERIC_BIN_SPECS: dict[str, list[float]] = {
    "fare_amount": [
        float("-inf"),
        5.0,
        7.0,
        9.0,
        11.5,
        14.5,
        18.5,
        25.0,
        40.0,
        52.0,
        float("inf"),
    ],
    "trip_distance_miles": [
        float("-inf"),
        0.7,
        1.1,
        1.6,
        2.2,
        3.0,
        4.5,
        7.0,
        12.0,
        20.0,
        float("inf"),
    ],
    "duration_minutes": [
        float("-inf"),
        4.0,
        6.0,
        8.0,
        10.5,
        13.0,
        16.5,
        21.0,
        28.0,
        40.0,
        float("inf"),
    ],
    "haversine_dist": [
        float("-inf"),
        0.5,
        0.85,
        1.25,
        1.75,
        2.4,
        3.5,
        5.5,
        9.0,
        14.0,
        float("inf"),
    ],
    "detour_ratio": [
        float("-inf"),
        1.0,
        1.1,
        1.18,
        1.25,
        1.33,
        1.42,
        1.55,
        1.75,
        2.1,
        float("inf"),
    ],
    "pickup_hour": [
        float("-inf"),
        6.0,
        8.0,
        10.0,
        12.0,
        14.0,
        16.0,
        18.0,
        20.0,
        22.0,
        float("inf"),
    ],
}

CATEGORICAL_FEATURES_PSI: tuple[str, ...] = (
    "rate_code_name",
    "vendor_name",
    "distance_bucket",
)


def render_psi_sql(gold_database: str, baseline_month: str) -> str:
    """Render monthly_psi_drift.sql with validated identifiers and YYYY-MM month."""
    db = _validate_identifier(gold_database, label="gold_database")
    bm = validate_batch_month(baseline_month)
    sql = PSI_SQL_PATH.read_text(encoding="utf-8").strip()
    sql = sql.replace("${gold_database}", db).replace("${baseline_month}", bm)
    if "${" in sql:
        raise ValueError("Unresolved template placeholders in monthly_psi_drift.sql")
    return sql


def compute_monthly_psi_matrix_pandas(
    df: Any,
    baseline_month: str,
) -> list[dict[str, Any]]:
    """Compute exact 9-feature monthly PSI matrix in Pandas (parity helper/tests)."""
    from taxi_ml.preprocessing import (
        classify_psi,
        compute_categorical_psi,
        compute_numeric_psi,
    )

    bm = validate_batch_month(baseline_month)
    base_df = df.loc[df["year_month"] == bm]
    if len(base_df) == 0:
        raise ValueError(f"Baseline month {bm!r} has zero rows")

    rows: list[dict[str, Any]] = []
    for ym in sorted(df["year_month"].astype(str).unique()):
        cur_df = df.loc[df["year_month"].astype(str) == ym]
        for feat, edges in NUMERIC_BIN_SPECS.items():
            psi = compute_numeric_psi(
                base_df[feat].astype(float).tolist(),
                cur_df[feat].astype(float).tolist(),
                bin_edges=edges,
            )
            rows.append(
                {
                    "baseline_month": bm,
                    "year_month": ym,
                    "feature_name": feat,
                    "feature_type": "numeric",
                    "baseline_rows": len(base_df),
                    "current_rows": len(cur_df),
                    "psi_value": round(psi, 6),
                    "drift_status": classify_psi(psi),
                }
            )
        for feat in CATEGORICAL_FEATURES_PSI:
            ref_counts = base_df[feat].fillna("Unknown").astype(str).value_counts()
            cur_counts = cur_df[feat].fillna("Unknown").astype(str).value_counts()
            psi = compute_categorical_psi(ref_counts.to_dict(), cur_counts.to_dict())
            rows.append(
                {
                    "baseline_month": bm,
                    "year_month": ym,
                    "feature_name": feat,
                    "feature_type": "categorical",
                    "baseline_rows": len(base_df),
                    "current_rows": len(cur_df),
                    "psi_value": round(psi, 6),
                    "drift_status": classify_psi(psi),
                }
            )
    rows.sort(key=lambda r: (r["year_month"], -r["psi_value"], r["feature_name"]))
    return rows


def _put_json_s3(s3_uri: str, payload: dict[str, Any]) -> None:
    import boto3

    parsed = urlparse(s3_uri)
    boto3.client("s3").put_object(
        Bucket=parsed.netloc,
        Key=parsed.path.lstrip("/"),
        Body=(json.dumps(payload, indent=2) + "\n").encode("utf-8"),
        ContentType="application/json",
        ServerSideEncryption="AES256",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compute monthly PSI drift report via Athena Engine v3."
    )
    parser.add_argument("--workgroup", default="taxi-dev-bi")
    parser.add_argument("--gold-database", default="taxi_gold")
    parser.add_argument("--baseline-month", default="2016-01")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--upload-s3-prefix", default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--fail-on-significant-drift", action="store_true")
    args = parser.parse_args(argv)

    import boto3

    athena = boto3.client("athena", region_name=args.region)
    sql = render_psi_sql(args.gold_database, args.baseline_month)
    rec = _run_athena_query(
        athena,
        name=f"monthly_psi_drift:{args.baseline_month}",
        query=sql,
        workgroup=args.workgroup,
        database=args.gold_database,
    )
    raw_rows = _fetch_all_rows(athena, rec["query_execution_id"])
    records = [
        {
            "baseline_month": r["baseline_month"],
            "year_month": r["year_month"],
            "feature_name": r["feature_name"],
            "feature_type": r["feature_type"],
            "baseline_rows": int(r["baseline_rows"]),
            "current_rows": int(r["current_rows"]),
            "psi_value": float(r["psi_value"]),
            "drift_status": r["drift_status"],
        }
        for r in raw_rows
    ]

    sig_count = sum(1 for r in records if r["drift_status"] == "significant_drift")
    mod_count = sum(1 for r in records if r["drift_status"] == "moderate_drift")
    run_ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "baseline_month": args.baseline_month,
        "query_execution_id": rec["query_execution_id"],
        "mb_scanned": rec["mb_scanned"],
        "est_cost_usd": estimate_athena_cost_usd(rec["bytes_scanned"]),
        "summary": {
            "total_comparisons": len(records),
            "moderate_drift_count": mod_count,
            "significant_drift_count": sig_count,
        },
        "records": records,
    }

    for r in records:
        print(
            f"  {r['year_month']} | {r['feature_name']:20s} | "
            f"{r['feature_type']:11s} | PSI={r['psi_value']:.6f} | {r['drift_status']}"
        )

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.upload_s3_prefix:
        prefix = args.upload_s3_prefix.rstrip("/")
        _put_json_s3(f"{prefix}/psi_drift_{run_ts}.json", report)
        _put_json_s3(f"{prefix}/latest.json", report)

    if args.fail_on_significant_drift and sig_count > 0:
        print(
            f"ERROR: {sig_count} feature(s) exceeded PSI significant_drift threshold.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
