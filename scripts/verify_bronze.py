"""Verify S3 Bronze objects against contracts/bronze/yellow_tripdata_v1.yaml."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = REPO_ROOT / "contracts" / "bronze" / "yellow_tripdata_v1.yaml"


def _run_aws(args: list[str]) -> str:
    result = subprocess.run(
        ["aws", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def _head_object(bucket: str, key: str) -> int:
    out = _run_aws(["s3api", "head-object", "--bucket", bucket, "--key", key])
    data = json.loads(out)
    return int(data["ContentLength"])


def _read_first_line(bucket: str, key: str) -> str:
    with tempfile.NamedTemporaryFile(suffix=".csv") as tmp:
        _run_aws(
            [
                "s3api",
                "get-object",
                "--bucket",
                bucket,
                "--key",
                key,
                "--range",
                "bytes=0-4095",
                tmp.name,
            ]
        )
        text = Path(tmp.name).read_text(encoding="utf-8", errors="replace")
        first_line = text.splitlines()[0]
        return first_line.lstrip("\ufeff").strip()


def verify_bronze(bucket: str, contract_path: Path = CONTRACT_PATH) -> int:
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    key_pattern = re.compile(contract["storage"]["s3_key_pattern"])
    expected_cols = [
        {col["name"], *col.get("aliases", [])} for col in contract["columns"]
    ]
    target_files: list[str] = contract["storage"]["target_files"]

    failures = 0
    for key in target_files:
        if not key_pattern.match(key):
            print(f"[FAIL] Key does not match contract pattern: {key}", file=sys.stderr)
            failures += 1
            continue

        try:
            size = _head_object(bucket, key)
        except subprocess.CalledProcessError as exc:
            err = exc.stderr.strip()
            print(
                f"[FAIL] Missing or inaccessible s3://{bucket}/{key}: {err}",
                file=sys.stderr,
            )
            failures += 1
            continue

        if size <= 0:
            print(f"[FAIL] Empty object: s3://{bucket}/{key}", file=sys.stderr)
            failures += 1
            continue

        header = _read_first_line(bucket, key)
        actual_cols = [c.strip() for c in header.split(",")]
        if len(actual_cols) != len(expected_cols) or any(
            actual not in allowed
            for actual, allowed in zip(actual_cols, expected_cols, strict=True)
        ):
            print(
                f"[FAIL] Header mismatch for {key}: "
                f"expected {expected_cols}, got {actual_cols}",
                file=sys.stderr,
            )
            failures += 1
            continue

        print(f"[OK] s3://{bucket}/{key} ({size:,} bytes, {len(actual_cols)} columns)")

    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bucket", required=True, help="Target S3 data-lake bucket name."
    )
    args = parser.parse_args()
    return verify_bronze(args.bucket)


if __name__ == "__main__":
    raise SystemExit(main())
