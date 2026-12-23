"""Contract loaders and metadata models for Bronze and Silver specifications."""

from __future__ import annotations

import os
import pkgutil
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts"


def resolve_contracts_dir(contracts_dir: Path | None = None) -> Path:
    """Resolve the contracts directory from argument, env var, or repo default."""
    if contracts_dir is not None:
        return Path(contracts_dir)
    env_dir = os.environ.get("TAXI_ETL_CONTRACTS_DIR")
    if env_dir:
        return Path(env_dir)
    return DEFAULT_CONTRACTS_DIR


def _load_contract_yaml(
    subdir: str,
    filename: str,
    *,
    path: Path | None = None,
    contracts_dir: Path | None = None,
) -> dict[str, Any]:
    """Load a contract YAML from explicit path, directory, cwd, or zip bundle.

    Supports:
    1. Explicit file ``path``.
    2. Repo/nested layout (``<contracts_dir>/<subdir>/<filename>``) and flat
       directory layout (``<contracts_dir>/<filename>``, e.g. Glue ``--extra-files``).
    3. Current working directory flat file (Glue driver staging dir).
    4. Bundled ``taxi_etl/_contracts/<subdir>/<filename>`` inside ``taxi_etl.zip``.
    """
    if path is not None:
        return _load_yaml(Path(path))

    explicit_dir = contracts_dir is not None or bool(
        os.environ.get("TAXI_ETL_CONTRACTS_DIR")
    )
    base_dir = resolve_contracts_dir(contracts_dir)
    candidates = [base_dir / subdir / filename, base_dir / filename]
    for candidate in candidates:
        if candidate.is_file():
            return _load_yaml(candidate)

    if not explicit_dir:
        cwd_candidate = Path.cwd() / filename
        if cwd_candidate.is_file():
            return _load_yaml(cwd_candidate)

        bundled = pkgutil.get_data("taxi_etl", f"_contracts/{subdir}/{filename}")
        if bundled is not None:
            return yaml.safe_load(bundled.decode("utf-8"))

    raise FileNotFoundError(
        f"Contract file {subdir}/{filename} not found under {base_dir}"
    )


@dataclass(frozen=True)
class BronzeColumnSpec:
    """Column specification from the Bronze CSV contract."""

    name: str
    raw_type: str
    nullable: bool
    silver_column: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class BronzeContract:
    """Parsed Bronze CSV data contract."""

    contract_id: str
    version: str
    fmt: str
    encoding: str
    header: bool
    delimiter: str
    s3_key_pattern: str
    columns: tuple[BronzeColumnSpec, ...]

    def validate_s3_key(self, path_or_key: str) -> bool:
        """Return True if an S3 key or s3:// URI matches the Bronze key regex."""
        if path_or_key.startswith("s3://"):
            parts = path_or_key.split("/", 3)
            key = parts[3] if len(parts) == 4 else ""
        else:
            key = path_or_key.lstrip("/")
        return re.match(self.s3_key_pattern, key) is not None

    def alias_to_canonical(self) -> dict[str, str]:
        """Map known header aliases (e.g. RatecodeID) to canonical Bronze names."""
        mapping: dict[str, str] = {}
        for col in self.columns:
            for alias in col.aliases:
                mapping[alias] = col.name
        return mapping

    def raw_to_silver_mapping(self) -> dict[str, str]:
        """Map canonical Bronze column names to standardized Silver column names."""
        return {col.name: col.silver_column for col in self.columns}


@dataclass(frozen=True)
class SilverColumnSpec:
    """Column specification from the Silver Iceberg contract."""

    name: str
    data_type: str
    nullable: bool
    lineage: bool = False


@dataclass(frozen=True)
class SilverContract:
    """Parsed Silver Iceberg data contract."""

    contract_id: str
    version: str
    table_format: str
    database: str
    clean_columns: tuple[SilverColumnSpec, ...]
    rejected_additional_columns: tuple[SilverColumnSpec, ...]
    business_dedupe_key: tuple[str, ...]
    validity_rules: dict[str, Any]
    reject_reasons: tuple[str, ...]
    max_rejected_ratio: float
    clean_partition_by: tuple[str, ...] = ("months(pickup_datetime)",)
    rejected_partition_by: tuple[str, ...] = ("days(ingested_at)",)

    def lineage_columns(self) -> tuple[SilverColumnSpec, ...]:
        """Return columns marked as lineage metadata."""
        return tuple(col for col in self.clean_columns if col.lineage)

    def required_columns(self) -> tuple[str, ...]:
        """Return non-nullable column names for trips_clean."""
        return tuple(col.name for col in self.clean_columns if not col.nullable)

    def column_types(self) -> dict[str, str]:
        """Map Silver column names to contract type strings."""
        return {col.name: col.data_type for col in self.clean_columns}


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_bronze_contract(
    path: Path | None = None,
    contracts_dir: Path | None = None,
) -> BronzeContract:
    """Load the Bronze Yellow Taxi CSV contract."""
    raw = _load_contract_yaml(
        "bronze",
        "yellow_tripdata_v1.yaml",
        path=path,
        contracts_dir=contracts_dir,
    )
    storage = raw["storage"]
    columns = tuple(
        BronzeColumnSpec(
            name=col["name"],
            raw_type=col["raw_type"],
            nullable=bool(col.get("nullable", True)),
            silver_column=col["silver_column"],
            aliases=tuple(col.get("aliases", ())),
        )
        for col in raw["columns"]
    )
    return BronzeContract(
        contract_id=raw["contract_id"],
        version=str(raw["version"]),
        fmt=storage["format"],
        encoding=storage["encoding"],
        header=bool(storage["header"]),
        delimiter=storage["delimiter"],
        s3_key_pattern=storage["s3_key_pattern"],
        columns=columns,
    )


def load_silver_contract(
    path: Path | None = None,
    contracts_dir: Path | None = None,
) -> SilverContract:
    """Load the Silver Iceberg trips contract."""
    raw = _load_contract_yaml(
        "silver",
        "trips_v1.yaml",
        path=path,
        contracts_dir=contracts_dir,
    )
    tables = raw["tables"]
    clean_columns = tuple(
        SilverColumnSpec(
            name=col["name"],
            data_type=col["type"],
            nullable=bool(col.get("nullable", True)),
            lineage=bool(col.get("lineage", False)),
        )
        for col in tables["trips_clean"]["columns"]
    )
    rejected_additional = tuple(
        SilverColumnSpec(
            name=col["name"],
            data_type=col["type"],
            nullable=bool(col.get("nullable", True)),
            lineage=bool(col.get("lineage", False)),
        )
        for col in tables["trips_rejected"]["additional_columns"]
    )
    return SilverContract(
        contract_id=raw["contract_id"],
        version=str(raw["version"]),
        table_format=raw["table_format"],
        database=raw["database"],
        clean_columns=clean_columns,
        rejected_additional_columns=rejected_additional,
        business_dedupe_key=tuple(tables["trips_clean"]["business_dedupe_key"]),
        validity_rules=dict(raw["validity_rules"]),
        reject_reasons=tuple(raw["reject_reasons"]),
        max_rejected_ratio=float(raw["data_quality"]["max_rejected_ratio"]),
        clean_partition_by=tuple(tables["trips_clean"]["partition_by"]),
        rejected_partition_by=tuple(tables["trips_rejected"]["partition_by"]),
    )


@dataclass(frozen=True)
class GoldColumnSpec:
    """Column specification from the Gold Star Schema v2 contract."""

    name: str
    data_type: str
    nullable: bool


@dataclass(frozen=True)
class GoldForeignKeySpec:
    """Foreign-key relationship from fact_trips to a Gold dimension."""

    column: str
    references_table: str
    references_column: str


@dataclass(frozen=True)
class GoldDimensionSpec:
    """Dimension table specification from the Gold Star Schema v2 contract."""

    name: str
    primary_key: str
    columns: tuple[GoldColumnSpec, ...]
    seed_source: str | None = None
    expected_rows: int | None = None
    grid_resolution_meters: int | None = None

    def column_names(self) -> tuple[str, ...]:
        """Return ordered column names for this dimension."""
        return tuple(col.name for col in self.columns)


@dataclass(frozen=True)
class GoldContract:
    """Parsed Gold Star Schema v2 Iceberg contract."""

    contract_id: str
    version: str
    table_format: str
    database: str
    unknown_member_key: int
    fact_partition_by: tuple[str, ...]
    fact_primary_key: tuple[str, ...]
    trip_id_hash_algorithm: str
    trip_id_hash_inputs: tuple[str, ...]
    prohibited_columns: tuple[str, ...]
    fact_columns: tuple[GoldColumnSpec, ...]
    foreign_keys: tuple[GoldForeignKeySpec, ...]
    dimensions: dict[str, GoldDimensionSpec]

    def fact_column_names(self) -> tuple[str, ...]:
        """Return fact_trips column names in contract order."""
        return tuple(col.name for col in self.fact_columns)

    def fact_column_types(self) -> dict[str, str]:
        """Map fact_trips column names to contract type strings."""
        return {col.name: col.data_type for col in self.fact_columns}


def load_gold_contract(
    path: Path | None = None,
    contracts_dir: Path | None = None,
) -> GoldContract:
    """Load the Gold Star Schema v2 Iceberg contract."""
    raw = _load_contract_yaml(
        "gold",
        "star_schema_v2.yaml",
        path=path,
        contracts_dir=contracts_dir,
    )
    fact = raw["fact_trips"]
    fact_columns = tuple(
        GoldColumnSpec(
            name=col["name"],
            data_type=col["type"],
            nullable=bool(col.get("nullable", True)),
        )
        for col in fact["columns"]
    )
    foreign_keys = tuple(
        GoldForeignKeySpec(
            column=fk["column"],
            references_table=fk["references_table"],
            references_column=fk["references_column"],
        )
        for fk in fact["foreign_keys"]
    )
    dimensions: dict[str, GoldDimensionSpec] = {}
    for dim_name, dim_raw in raw["dimensions"].items():
        dim_cols = tuple(
            GoldColumnSpec(
                name=col["name"],
                data_type=col["type"],
                nullable=bool(col.get("nullable", True)),
            )
            for col in dim_raw["columns"]
        )
        dimensions[dim_name] = GoldDimensionSpec(
            name=dim_name,
            primary_key=dim_raw["primary_key"],
            columns=dim_cols,
            seed_source=dim_raw.get("seed_source"),
            expected_rows=dim_raw.get("expected_rows"),
            grid_resolution_meters=dim_raw.get("grid_resolution_meters"),
        )
    return GoldContract(
        contract_id=raw["contract_id"],
        version=str(raw["version"]),
        table_format=raw["table_format"],
        database=raw["database"],
        unknown_member_key=int(raw["unknown_member_key"]),
        fact_partition_by=tuple(fact["partition_by"]),
        fact_primary_key=tuple(fact["primary_key"]),
        trip_id_hash_algorithm=fact["trip_id_hash"]["algorithm"],
        trip_id_hash_inputs=tuple(fact["trip_id_hash"]["inputs"]),
        prohibited_columns=tuple(fact["prohibited_columns"]),
        fact_columns=fact_columns,
        foreign_keys=foreign_keys,
        dimensions=dimensions,
    )
