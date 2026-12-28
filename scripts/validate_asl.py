"""Validate AWS Step Functions ASL JSON templates under infra/statemachine/."""

from __future__ import annotations

import json
import sys
from collections import deque
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
STATEMACHINE_DIR = REPO_ROOT / "infra" / "statemachine"

VALID_STATE_TYPES = {
    "Pass",
    "Task",
    "Choice",
    "Wait",
    "Succeed",
    "Fail",
    "Parallel",
    "Map",
}

TEMPLATE_PLACEHOLDERS: dict[str, str] = {
    "${silver_glue_job_name}": "taxi-dev-bronze-to-silver",
    "${gold_glue_job_name}": "taxi-dev-silver-to-gold",
    "${sns_topic_arn}": "arn:aws:sns:us-east-1:123456789012:taxi-dev-etl-alerts",
    "${data_lake_bucket_name}": "taxi-dev-lake-123456789012",
    "${taxi_etl_state_machine_arn}": (
        "arn:aws:states:us-east-1:123456789012:stateMachine:taxi-dev-etl"
    ),
    "${backfill_max_concurrency}": "1",
    "${silver_database_name}": "taxi_silver",
    "${gold_database_name}": "taxi_gold",
    "${athena_workgroup_name}": "taxi-dev-bi",
    "${vw_trip_enriched_sql_json}": (
        '"CREATE OR REPLACE VIEW taxi_gold.vw_trip_enriched AS SELECT 1"'
    ),
    "${mart_daily_kpi_ddl_sql_json}": (
        '"CREATE TABLE IF NOT EXISTS taxi_gold.mart_daily_kpi (id int)"'
    ),
    "${mart_hourly_demand_ddl_sql_json}": (
        '"CREATE TABLE IF NOT EXISTS taxi_gold.mart_hourly_demand (id int)"'
    ),
    "${mart_payment_mix_ddl_sql_json}": (
        '"CREATE TABLE IF NOT EXISTS taxi_gold.mart_payment_mix (id int)"'
    ),
    "${mart_rate_code_mix_ddl_sql_json}": (
        '"CREATE TABLE IF NOT EXISTS taxi_gold.mart_rate_code_mix (id int)"'
    ),
    "${mart_daily_kpi_insert_sql_json}": (
        '"INSERT INTO taxi_gold.mart_daily_kpi SELECT 1"'
    ),
    "${mart_hourly_demand_insert_sql_json}": (
        '"INSERT INTO taxi_gold.mart_hourly_demand SELECT 1"'
    ),
    "${mart_payment_mix_insert_sql_json}": (
        '"INSERT INTO taxi_gold.mart_payment_mix SELECT 1"'
    ),
    "${mart_rate_code_mix_insert_sql_json}": (
        '"INSERT INTO taxi_gold.mart_rate_code_mix SELECT 1"'
    ),
}


def render_asl_template(path: Path) -> dict[str, Any]:
    """Substitute Terraform templatefile placeholders and parse ASL JSON."""
    raw = path.read_text(encoding="utf-8")
    for placeholder, sample in TEMPLATE_PLACEHOLDERS.items():
        raw = raw.replace(placeholder, sample)
    return json.loads(raw)


def _outgoing_targets(state: dict[str, Any]) -> list[str]:
    targets: list[str] = []
    if "Next" in state:
        targets.append(state["Next"])
    if "Default" in state:
        targets.append(state["Default"])
    for choice in state.get("Choices", []):
        if "Next" in choice:
            targets.append(choice["Next"])
    for catcher in state.get("Catch", []):
        if "Next" in catcher:
            targets.append(catcher["Next"])
    return targets


def _validate_state_machine_block(
    block: dict[str, Any],
    context: str,
) -> list[str]:
    errors: list[str] = []
    start_at = block.get("StartAt")
    states = block.get("States")

    if not isinstance(start_at, str) or not start_at:
        return [f"{context}: missing or invalid 'StartAt'"]
    if not isinstance(states, dict) or not states:
        return [f"{context}: missing or empty 'States'"]
    if start_at not in states:
        errors.append(f"{context}: StartAt {start_at!r} not found in States")

    has_terminal = False
    for name, state in states.items():
        sc = f"{context}.{name}"
        if not isinstance(state, dict):
            errors.append(f"{sc}: state definition must be an object")
            continue

        state_type = state.get("Type")
        if state_type not in VALID_STATE_TYPES:
            errors.append(f"{sc}: invalid Type {state_type!r}")
            continue

        if state_type == "Task" and not isinstance(state.get("Resource"), str):
            errors.append(f"{sc}: Task state missing string 'Resource'")
        if state_type == "Choice" and (
            not isinstance(state.get("Choices"), list) or not state["Choices"]
        ):
            errors.append(f"{sc}: Choice state missing non-empty 'Choices'")
        if state_type == "Map":
            processor = state.get("ItemProcessor")
            if not isinstance(processor, dict):
                errors.append(f"{sc}: Map state missing 'ItemProcessor'")
            else:
                errors.extend(
                    _validate_state_machine_block(processor, f"{sc}.ItemProcessor")
                )
        if state_type == "Parallel":
            branches = state.get("Branches")
            if not isinstance(branches, list) or not branches:
                errors.append(f"{sc}: Parallel state missing non-empty 'Branches'")
            else:
                for idx, branch in enumerate(branches):
                    errors.extend(
                        _validate_state_machine_block(branch, f"{sc}.Branches[{idx}]")
                    )

        for rule in state.get("Retry", []):
            if not isinstance(rule.get("ErrorEquals"), list) or not rule["ErrorEquals"]:
                errors.append(f"{sc}: Retry rule missing non-empty 'ErrorEquals'")

        for catcher in state.get("Catch", []):
            if (
                not isinstance(catcher.get("ErrorEquals"), list)
                or not catcher["ErrorEquals"]
            ):
                errors.append(f"{sc}: Catch rule missing non-empty 'ErrorEquals'")
            if catcher.get("Next") not in states:
                errors.append(
                    f"{sc}: Catch target {catcher.get('Next')!r} not found in States"
                )

        for target in _outgoing_targets(state):
            if target not in states:
                errors.append(f"{sc}: transition target {target!r} not found in States")

        if state.get("End") is True or state_type in {"Succeed", "Fail"}:
            has_terminal = True

    if not has_terminal:
        errors.append(f"{context}: no terminal state (End: true, Succeed, or Fail)")

    if start_at in states:
        visited: set[str] = set()
        queue = deque([start_at])
        while queue:
            current = queue.popleft()
            if current in visited or current not in states:
                continue
            visited.add(current)
            queue.extend(_outgoing_targets(states[current]))
        unreachable = sorted(set(states.keys()) - visited)
        if unreachable:
            errors.append(f"{context}: unreachable states: {unreachable}")

    return errors


def validate_asl_file(path: Path) -> list[str]:
    """Validate a single ASL template file and return a list of errors."""
    try:
        asl = render_asl_template(path)
    except json.JSONDecodeError as exc:
        return [f"{path.name}: invalid JSON after placeholder rendering: {exc}"]
    return _validate_state_machine_block(asl, path.name)


def main() -> int:
    files = sorted(STATEMACHINE_DIR.glob("*.asl.json"))
    if not files:
        print(f"No *.asl.json files found under {STATEMACHINE_DIR}", file=sys.stderr)
        return 1

    all_errors: list[str] = []
    for path in files:
        errors = validate_asl_file(path)
        if errors:
            all_errors.extend(errors)
        else:
            print(f"OK: {path.relative_to(REPO_ROOT)}")

    if all_errors:
        print("ASL validation failed:", file=sys.stderr)
        for err in all_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"Validated {len(files)} ASL state machine template(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
