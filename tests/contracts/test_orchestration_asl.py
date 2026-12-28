"""Contract tests for Step Functions ASL and EventBridge input transformer."""

from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from scripts.validate_asl import render_asl_template

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
ASL_PATH = REPO_ROOT / "infra" / "statemachine" / "taxi_etl.asl.json"
MAINTENANCE_ASL_PATH = (
    REPO_ROOT / "infra" / "statemachine" / "taxi_iceberg_maintenance.asl.json"
)
ORCHESTRATION_TF_PATH = REPO_ROOT / "infra" / "modules" / "orchestration" / "main.tf"
S3_EVENT_SCHEMA_PATH = (
    REPO_ROOT / "contracts" / "events" / "s3_ingest_event.schema.json"
)


def _render_asl() -> dict[str, Any]:
    return render_asl_template(ASL_PATH)


def _outgoing_targets(state: dict[str, Any]) -> set[str]:
    targets: set[str] = set()
    if "Next" in state:
        targets.add(state["Next"])
    if "Default" in state:
        targets.add(state["Default"])
    for choice in state.get("Choices", []):
        if "Next" in choice:
            targets.add(choice["Next"])
    for catcher in state.get("Catch", []):
        if "Next" in catcher:
            targets.add(catcher["Next"])
    return targets


def test_taxi_etl_asl_template_renders_valid_state_machine() -> None:
    asl = _render_asl()
    states = asl["States"]
    start_at = asl["StartAt"]

    assert start_at == "ParseEvent"
    assert start_at in states

    for name, state in states.items():
        for target in _outgoing_targets(state):
            assert target in states, f"State {name!r} targets missing state {target!r}"

    # Every state must be reachable from StartAt
    visited: set[str] = set()
    queue = deque([start_at])
    while queue:
        current = queue.popleft()
        if current in visited:
            continue
        visited.add(current)
        queue.extend(_outgoing_targets(states[current]))
    assert visited == set(states.keys()), (
        f"Unreachable states: {sorted(set(states.keys()) - visited)}"
    )

    assert any(s.get("End") is True for s in states.values())
    assert any(s.get("Type") == "Fail" for s in states.values())


def test_taxi_etl_asl_enforces_sync_glue_retry_catch_and_dq_gate() -> None:
    states = _render_asl()["States"]

    silver = states["BronzeToSilver"]
    gold = states["SilverToGold"]

    for job_state in (silver, gold):
        assert job_state["Resource"] == "arn:aws:states:::glue:startJobRun.sync"
        retried_errors = {
            err for rule in job_state["Retry"] for err in rule["ErrorEquals"]
        }
        assert "Glue.ConcurrentRunsExceededException" in retried_errors
        assert any(
            c["ErrorEquals"] == ["States.ALL"] and c["Next"] == "NotifyFailure"
            for c in job_state["Catch"]
        )

    assert silver["Parameters"]["Arguments"]["--INPUT_PATH.$"] == "$.parsed.input_path"
    assert silver["Parameters"]["Arguments"]["--BATCH_ID.$"] == "$.parsed.batch_id"
    assert gold["Parameters"]["Arguments"]["--BATCH_MONTHS.$"] == "$.parsed.batch_month"
    assert gold["Parameters"]["Arguments"]["--BATCH_ID.$"] == "$.parsed.batch_id"

    read_dq = states["ReadDQReport"]
    assert read_dq["Resource"] == "arn:aws:states:::aws-sdk:s3:getObject"

    gate = states["DataQualityGate"]
    assert gate["Type"] == "Choice"
    assert gate["Choices"][0]["Variable"] == "$.dq.report.passed"
    assert gate["Choices"][0]["BooleanEquals"] is True
    assert gate["Choices"][0]["Next"] == "SilverToGold"
    assert gate["Default"] == "RecordDQFailure"
    assert states["RecordDQFailure"]["Next"] == "NotifyFailure"

    assert states["NotifySuccess"]["Resource"] == "arn:aws:states:::sns:publish"
    assert states["NotifySuccess"]["End"] is True
    assert states["NotifyFailure"]["Resource"] == "arn:aws:states:::sns:publish"
    assert states["NotifyFailure"]["Next"] == "PipelineFailed"
    assert states["PipelineFailed"]["Type"] == "Fail"


def test_taxi_etl_asl_wires_athena_view_and_parallel_build_marts() -> None:
    states = _render_asl()["States"]

    assert states["SilverToGold"]["Next"] == "EnsureTripEnrichedView"
    view_state = states["EnsureTripEnrichedView"]
    assert view_state["Resource"] == "arn:aws:states:::athena:startQueryExecution.sync"
    assert view_state["Parameters"]["WorkGroup"] == "taxi-dev-bi"
    assert view_state["Parameters"]["QueryExecutionContext"]["Database"] == "taxi_gold"
    assert "ResultConfiguration" not in view_state["Parameters"]
    assert view_state["Next"] == "PrepareMartParams"

    prep_state = states["PrepareMartParams"]
    assert "month_start_sql.$" in prep_state["Parameters"]
    assert prep_state["Next"] == "BuildMarts"

    build_marts = states["BuildMarts"]
    assert build_marts["Type"] == "Parallel"
    assert len(build_marts["Branches"]) == 4
    assert build_marts["Next"] == "NotifySuccess"
    assert any(
        c["ErrorEquals"] == ["States.ALL"] and c["Next"] == "NotifyFailure"
        for c in build_marts["Catch"]
    )

    for branch in build_marts["Branches"]:
        b_states = branch["States"]
        start = branch["StartAt"]
        assert start.startswith("EnsureMart")
        assert len(b_states) == 3
        delete_name = b_states[start]["Next"]
        insert_name = b_states[delete_name]["Next"]
        for s_name in (start, delete_name, insert_name):
            task = b_states[s_name]
            assert (
                task["Resource"] == "arn:aws:states:::athena:startQueryExecution.sync"
            )
            assert task["Parameters"]["WorkGroup"] == "taxi-dev-bi"
            assert "ResultConfiguration" not in task["Parameters"]
            assert task.get("Retry")
        assert "ExecutionParameters.$" in b_states[insert_name]["Parameters"]
        assert "ResultPath" in b_states[start] and b_states[start]["ResultPath"] is None
        assert (
            "ResultPath" in b_states[delete_name]
            and b_states[delete_name]["ResultPath"] is None
        )
        assert (
            b_states[insert_name]["ResultSelector"]["QueryExecutionId.$"]
            == "$.QueryExecution.QueryExecutionId"
        )
        assert b_states[insert_name]["End"] is True


def test_iceberg_maintenance_asl_runs_optimize_and_vacuum_serially() -> None:
    asl = render_asl_template(MAINTENANCE_ASL_PATH)
    states = asl["States"]

    assert asl["StartAt"] == "ResolveMaintenanceTables"
    tables = [
        t["table"] for t in states["ResolveMaintenanceTables"]["Result"]["tables"]
    ]
    assert tables == [
        "taxi_silver.trips_clean",
        "taxi_silver.trips_rejected",
        "taxi_gold.fact_trips",
        "taxi_gold.mart_daily_kpi",
        "taxi_gold.mart_hourly_demand",
        "taxi_gold.mart_payment_mix",
        "taxi_gold.mart_rate_code_mix",
    ]

    map_state = states["MaintainIcebergTables"]
    assert map_state["Type"] == "Map"
    assert map_state["MaxConcurrency"] == 1
    assert map_state["ItemProcessor"]["ProcessorConfig"]["Mode"] == "INLINE"
    inner = map_state["ItemProcessor"]["States"]
    assert (
        inner["OptimizeIcebergTable"]["Resource"]
        == "arn:aws:states:::athena:startQueryExecution.sync"
    )
    assert inner["OptimizeIcebergTable"]["Next"] == "VacuumIcebergTable"
    assert (
        inner["VacuumIcebergTable"]["Resource"]
        == "arn:aws:states:::athena:startQueryExecution.sync"
    )
    assert inner["VacuumIcebergTable"]["End"] is True
    assert (
        states["NotifyMaintenanceSuccess"]["Resource"] == "arn:aws:states:::sns:publish"
    )
    assert (
        states["NotifyMaintenanceFailure"]["Resource"] == "arn:aws:states:::sns:publish"
    )
    assert states["MaintenanceFailed"]["Type"] == "Fail"


def test_eventbridge_input_transformer_conforms_to_s3_ingest_event_contract() -> None:
    tf_text = ORCHESTRATION_TF_PATH.read_text(encoding="utf-8")
    match = re.search(
        r"input_template\s*=\s*<<EOT\s*\n(.*?)\nEOT",
        tf_text,
        re.DOTALL,
    )
    assert match is not None, "Could not find input_template heredoc in main.tf"

    template = match.group(1).strip()
    rendered_event = (
        template.replace("<bucket>", "taxi-dev-lake-123456789012")
        .replace(
            "<key>",
            "bronze/yellow_tripdata/year=2016/month=02/yellow_tripdata_2016-02.csv",
        )
        .replace("<size>", "1954892104")
        .replace("<etag>", "d41d8cd98f00b204e9800998ecf8427e")
        .replace("<event_time>", "2026-12-23T14:00:00Z")
    )
    payload = json.loads(rendered_event)

    schema = json.loads(S3_EVENT_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(
        schema,
        format_checker=jsonschema.FormatChecker(),
    )
    validator.validate(payload)
    assert isinstance(payload["size"], int)


def _render_backfill_asl() -> dict[str, Any]:
    backfill_path = REPO_ROOT / "infra" / "statemachine" / "taxi_etl_backfill.asl.json"
    raw = backfill_path.read_text(encoding="utf-8")
    rendered = (
        raw.replace("${data_lake_bucket_name}", "taxi-dev-lake-123456789012")
        .replace(
            "${taxi_etl_state_machine_arn}",
            "arn:aws:states:us-east-1:123456789012:stateMachine:taxi-dev-etl",
        )
        .replace(
            "${sns_topic_arn}",
            "arn:aws:sns:us-east-1:123456789012:taxi-dev-etl-alerts",
        )
        .replace("${backfill_max_concurrency}", "1")
    )
    return json.loads(rendered)


def test_backfill_asl_uses_distributed_map_and_safe_concurrency() -> None:
    asl = _render_backfill_asl()
    states = asl["States"]

    assert asl["StartAt"] == "ResolvePrefix"
    visited: set[str] = set()
    queue = deque([asl["StartAt"]])
    while queue:
        current = queue.popleft()
        if current in visited:
            continue
        visited.add(current)
        queue.extend(_outgoing_targets(states[current]))
    assert visited == set(states.keys())

    map_state = states["BackfillBronzeObjects"]
    assert map_state["Type"] == "Map"
    assert map_state["MaxConcurrency"] == 1
    assert map_state["ItemReader"]["Resource"] == "arn:aws:states:::s3:listObjectsV2"

    processor = map_state["ItemProcessor"]
    assert processor["ProcessorConfig"]["Mode"] == "DISTRIBUTED"
    assert processor["ProcessorConfig"]["ExecutionType"] == "STANDARD"

    inner = processor["States"]
    filter_state = inner["FilterSupportedBronzeFile"]
    assert filter_state["Type"] == "Choice"
    patterns = [rule["And"][0]["StringMatches"] for rule in filter_state["Choices"]]
    assert "bronze/yellow_tripdata/*.csv" in patterns
    assert "bronze/yellow_tripdata/*.parquet" in patterns
    assert all(
        rule["And"][1]["NumericGreaterThan"] == 0 for rule in filter_state["Choices"]
    )

    invoke = inner["InvokeTaxiEtl"]
    assert invoke["Resource"] == "arn:aws:states:::states:startExecution.sync:2"
    # s3:listObjectsV2 ItemReader emits "Etag" (lowercase t), not "ETag".
    assert invoke["Parameters"]["Input"]["etag.$"] == "$.Etag"
    assert states["NotifyBackfillSuccess"]["Resource"] == "arn:aws:states:::sns:publish"
    assert states["NotifyBackfillFailure"]["Resource"] == "arn:aws:states:::sns:publish"
    assert states["BackfillFailed"]["Type"] == "Fail"


def test_legacy_triggers_and_v1_glue_scripts_removed() -> None:
    assert not (REPO_ROOT / "src" / "triggers_legacy").exists()
    assert not (REPO_ROOT / "src" / "glue").exists()
