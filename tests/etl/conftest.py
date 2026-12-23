"""Shared local PySpark and Iceberg fixtures for Phase 2+ ETL tests."""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Generator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

ICEBERG_SPARK_RUNTIME_PACKAGE = (
    "org.apache.iceberg:iceberg-spark-runtime-3.5_2.12:1.7.1"
)


def _spark_marker_explicitly_requested(config: pytest.Config) -> bool:
    markexpr = (config.option.markexpr or "").strip()
    return "spark" in markexpr and "not spark" not in markexpr


@pytest.fixture(scope="session")
def spark(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
) -> Generator[SparkSession, None, None]:
    """Create a session-scoped local SparkSession with Iceberg HadoopCatalog."""
    if importlib.util.find_spec("pyspark") is None and not (
        _spark_marker_explicitly_requested(request.config)
    ):
        pytest.skip(
            "pyspark is not installed; run with `uv run --group etl pytest -m spark`"
        )

    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)

    from taxi_etl.common.spark import create_spark_session

    warehouse_dir: Path = tmp_path_factory.mktemp("iceberg_warehouse")
    session = create_spark_session(
        app_name="taxi-etl-spark-tests",
        master="local[2]",
        extra_conf={
            "spark.driver.host": "127.0.0.1",
            "spark.driver.bindAddress": "127.0.0.1",
            "spark.ui.enabled": "false",
            "spark.sql.shuffle.partitions": "2",
            "spark.jars.packages": ICEBERG_SPARK_RUNTIME_PACKAGE,
            "spark.sql.extensions": (
                "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions"
            ),
            "spark.sql.catalog.local": "org.apache.iceberg.spark.SparkCatalog",
            "spark.sql.catalog.local.type": "hadoop",
            "spark.sql.catalog.local.warehouse": str(warehouse_dir),
        },
    )
    try:
        yield session
    finally:
        session.stop()
