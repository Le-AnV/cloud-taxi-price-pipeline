"""Contract tests for the Athena taxi-bi Terraform module."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
ATHENA_MAIN_TF = REPO_ROOT / "infra" / "modules" / "athena_bi" / "main.tf"


def test_athena_workgroup_enforces_scan_limit_engine_v3_and_encryption() -> None:
    text = ATHENA_MAIN_TF.read_text(encoding="utf-8")

    assert "enforce_workgroup_configuration    = true" in text
    assert (
        "bytes_scanned_cutoff_per_query     = var.bytes_scanned_cutoff_per_query"
        in text
    )
    assert 'selected_engine_version = "Athena engine version 3"' in text
    assert 'encryption_option = "SSE_S3"' in text
    assert "output_location = local.results_s3_uri" in text


def test_athena_bi_readonly_policy_cannot_delete_or_write_data_layers() -> None:
    text = ATHENA_MAIN_TF.read_text(encoding="utf-8")

    assert "s3:DeleteObject" not in text
    assert not re.search(r'actions\s*=\s*\[[^\]]*"\*"', text)

    # s3:PutObject must only appear in the Athena results statement
    put_blocks = [
        stmt
        for stmt in re.findall(r"statement\s*\{(.*?)\n  \}", text, re.DOTALL)
        if '"s3:PutObject"' in stmt
    ]
    assert len(put_blocks) == 1
    assert "local.results_arn" in put_blocks[0]
    assert "/gold/*" not in put_blocks[0]
    assert "/silver/*" not in put_blocks[0]
