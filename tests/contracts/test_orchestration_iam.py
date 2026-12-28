"""Contract tests for orchestration IAM least privilege and ASL validator."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts.validate_asl import STATEMACHINE_DIR, validate_asl_file

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
IAM_TF_PATH = REPO_ROOT / "infra" / "modules" / "orchestration" / "iam.tf"


def _extract_hcl_block(text: str, header_prefix: str) -> str:
    idx = text.find(header_prefix)
    assert idx != -1, f"Missing HCL block: {header_prefix}"
    brace_start = text.find("{", idx)
    depth = 0
    for pos in range(brace_start, len(text)):
        if text[pos] == "{":
            depth += 1
        elif text[pos] == "}":
            depth -= 1
            if depth == 0:
                return text[brace_start : pos + 1]
    raise AssertionError(f"Unclosed HCL block: {header_prefix}")


def test_orchestration_trust_policies_enforce_confused_deputy_conditions() -> None:
    text = IAM_TF_PATH.read_text(encoding="utf-8")
    for block_name in (
        'data "aws_iam_policy_document" "sfn_assume_role"',
        'data "aws_iam_policy_document" "eventbridge_assume_role"',
        'data "aws_iam_policy_document" "sfn_backfill_assume_role"',
        'data "aws_iam_policy_document" "sfn_maintenance_assume_role"',
    ):
        block = _extract_hcl_block(text, block_name)
        assert '"aws:SourceAccount"' in block, f"{block_name} missing aws:SourceAccount"
        assert '"aws:SourceArn"' in block, f"{block_name} missing aws:SourceArn"


def test_orchestration_iam_has_no_wildcard_actions_and_scopes_core_resources() -> None:
    text = IAM_TF_PATH.read_text(encoding="utf-8")
    assert not re.search(r'actions\s*=\s*\[[^\]]*"\*"', text)
    assert not re.search(r'actions\s*=\s*\[[^\]]*:\*"', text)

    role_names = re.findall(
        r'resource\s+"aws_iam_role"\s+"[^"]+"\s*\{\s*name\s*=\s*"([^"]+)"',
        text,
    )
    assert len(role_names) == 4
    for role_name in role_names:
        assert role_name.startswith("taxi-${var.environment}-")

    scoped_actions = (
        "athena:StartQueryExecution",
        "glue:StartJobRun",
        "s3:GetObject",
        "s3:ListBucket",
        "sns:Publish",
        "states:StartExecution",
    )
    for stmt in re.findall(r"statement\s*\{(.*?)\n  \}", text, re.DOTALL):
        for action in scoped_actions:
            if f'"{action}"' in stmt:
                assert not re.search(r'resources\s*=\s*\[\s*"\*"\s*\]', stmt), (
                    f"Action {action} must not use resources = ['*']"
                )


def test_validate_asl_script_passes_all_state_machines() -> None:
    asl_files = sorted(STATEMACHINE_DIR.glob("*.asl.json"))
    assert len(asl_files) >= 3
    for path in asl_files:
        assert validate_asl_file(path) == [], f"ASL errors in {path.name}"
