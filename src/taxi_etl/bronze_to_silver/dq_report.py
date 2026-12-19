"""DQ report JSON builder and S3/local writer aligned with C4 event contract."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from taxi_etl.bronze_to_silver.validation import BatchDQMetrics


def _format_utc_timestamp(ts: datetime | None = None) -> str:
    """Format a UTC timestamp as RFC 3339 / ISO 8601 date-time with Z suffix."""
    resolved = ts or datetime.now(UTC)
    utc_ts = (
        resolved.astimezone(UTC)
        if resolved.tzinfo is not None
        else resolved.replace(tzinfo=UTC)
    )
    return utc_ts.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_dq_report_payload(
    metrics: BatchDQMetrics,
    *,
    job_name: str,
    job_run_id: str,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build a JSON-serializable DQ report matching glue_job_dq_report.schema.json."""
    for label, value in (
        ("batch_id", metrics.batch_id),
        ("source_file", metrics.source_file),
        ("job_name", job_name),
        ("job_run_id", job_run_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} must be a non-empty string")

    if metrics.rows_in != metrics.rows_clean + metrics.rows_rejected:
        raise ValueError(
            f"Conservation rule violated: rows_in ({metrics.rows_in}) != "
            f"rows_clean ({metrics.rows_clean}) + "
            f"rows_rejected ({metrics.rows_rejected})"
        )
    if not (0.0 <= metrics.rejected_ratio <= 1.0):
        raise ValueError(
            f"rejected_ratio must be in [0.0, 1.0], got {metrics.rejected_ratio}"
        )
    if not (0.0 < metrics.max_rejected_ratio <= 1.0):
        raise ValueError(
            "max_rejected_ratio must be in (0.0, 1.0], "
            f"got {metrics.max_rejected_ratio}"
        )

    reason_counts = {
        str(reason): int(count)
        for reason, count in sorted(metrics.reject_reason_counts.items())
    }
    for reason, count in reason_counts.items():
        if count < 0:
            raise ValueError(
                f"reject_reason_counts[{reason!r}] must be >= 0, got {count}"
            )

    return {
        "batch_id": metrics.batch_id.strip(),
        "source_file": metrics.source_file.strip(),
        "job_name": job_name.strip(),
        "job_run_id": job_run_id.strip(),
        "rows_in": int(metrics.rows_in),
        "rows_clean": int(metrics.rows_clean),
        "rows_rejected": int(metrics.rows_rejected),
        "rejected_ratio": float(metrics.rejected_ratio),
        "max_rejected_ratio": float(metrics.max_rejected_ratio),
        "reject_reason_counts": reason_counts,
        "passed": bool(metrics.passed),
        "generated_at": _format_utc_timestamp(generated_at),
    }


def parse_s3_uri(uri: str) -> tuple[str, str]:
    """Parse an s3://bucket/key URI into (bucket, key)."""
    if not isinstance(uri, str) or not uri.startswith("s3://"):
        raise ValueError(f"Expected s3:// URI, got: {uri!r}")
    remainder = uri[len("s3://") :]
    if "/" not in remainder:
        raise ValueError(f"S3 URI is missing object key: {uri!r}")
    bucket, key = remainder.split("/", 1)
    if not bucket or not key or key.endswith("/"):
        raise ValueError(
            f"Invalid S3 object URI (bucket and file key required): {uri!r}"
        )
    return bucket, key


def resolve_dq_report_path(dq_report_path: str, batch_id: str) -> str:
    """Resolve an explicit JSON output path or prefix directory into a file path."""
    if not isinstance(dq_report_path, str) or not dq_report_path.strip():
        raise ValueError("dq_report_path must be a non-empty string")
    if not isinstance(batch_id, str) or not batch_id.strip():
        raise ValueError("batch_id must be a non-empty string")

    normalized = dq_report_path.strip()
    clean_batch_id = batch_id.strip()
    if "/" in clean_batch_id or "\\" in clean_batch_id or ".." in clean_batch_id:
        raise ValueError(f"Invalid batch_id for report filename: {batch_id!r}")

    if normalized.endswith("/"):
        return f"{normalized}{clean_batch_id}.json"

    if not normalized.startswith("s3://"):
        local_path = Path(normalized)
        if local_path.is_dir():
            return str(local_path / f"{clean_batch_id}.json")

    return normalized


def write_dq_report(
    payload: Mapping[str, Any],
    output_path: str,
    *,
    s3_client: Any | None = None,
) -> str:
    """Write a DQ report JSON payload to an S3 URI or local filesystem path."""
    if not isinstance(output_path, str) or not output_path.strip():
        raise ValueError("output_path must be a non-empty string")

    target = output_path.strip()
    body = json.dumps(dict(payload), indent=2, sort_keys=True) + "\n"

    if target.startswith("s3://"):
        bucket, key = parse_s3_uri(target)
        client = s3_client
        if client is None:
            import boto3

            client = boto3.client("s3")
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=body.encode("utf-8"),
            ContentType="application/json",
        )
        return target

    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return str(path)
