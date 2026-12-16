"""Contract test ensuring FastAPI OpenAPI schema matches committed snapshot."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from backend.app import app

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
OPENAPI_SNAPSHOT = REPO_ROOT / "contracts" / "api" / "openapi.v1.json"


def test_fastapi_openapi_matches_committed_v1_snapshot() -> None:
    assert OPENAPI_SNAPSHOT.exists(), (
        f"Missing OpenAPI snapshot at {OPENAPI_SNAPSHOT}. "
        "Run `uv run python scripts/export_openapi.py`."
    )
    committed = json.loads(OPENAPI_SNAPSHOT.read_text(encoding="utf-8"))
    live = app.openapi()
    assert live == committed, (
        "FastAPI OpenAPI schema drifted from contracts/api/openapi.v1.json. "
        "Run `uv run python scripts/export_openapi.py` and review the diff."
    )
