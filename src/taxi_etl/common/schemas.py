"""Contract-driven schema helpers with lazy PySpark StructType builders."""

from __future__ import annotations

from typing import TYPE_CHECKING

from taxi_etl.common.contracts import (
    BronzeContract,
    GoldContract,
    SilverContract,
    load_bronze_contract,
    load_gold_contract,
    load_silver_contract,
)

if TYPE_CHECKING:
    from pyspark.sql.types import DataType, StructType


def bronze_column_names(contract: BronzeContract | None = None) -> tuple[str, ...]:
    """Return canonical Bronze column names in contract order."""
    bronze = contract or load_bronze_contract()
    return tuple(col.name for col in bronze.columns)


def silver_clean_column_names(
    contract: SilverContract | None = None,
) -> tuple[str, ...]:
    """Return Silver trips_clean column names in contract order."""
    silver = contract or load_silver_contract()
    return tuple(col.name for col in silver.clean_columns)


def silver_rejected_column_names(
    contract: SilverContract | None = None,
) -> tuple[str, ...]:
    """Return Silver trips_rejected column names in contract order."""
    silver = contract or load_silver_contract()
    return tuple(
        col.name for col in (*silver.clean_columns, *silver.rejected_additional_columns)
    )


def _spark_type_for(type_name: str) -> DataType:
    """Map a contract type string to a PySpark DataType instance."""
    from pyspark.sql.types import (
        BooleanType,
        DateType,
        DoubleType,
        IntegerType,
        LongType,
        StringType,
        TimestampType,
    )

    type_map: dict[str, DataType] = {
        "string": StringType(),
        "int": IntegerType(),
        "bigint": LongType(),
        "double": DoubleType(),
        "timestamp": TimestampType(),
        "date": DateType(),
        "boolean": BooleanType(),
    }
    try:
        return type_map[type_name.lower()]
    except KeyError as exc:
        raise ValueError(f"Unsupported contract data type: {type_name!r}") from exc


def build_bronze_schema(contract: BronzeContract | None = None) -> StructType:
    """Build the explicit PySpark StructType for raw Bronze CSV ingestion."""
    from pyspark.sql.types import StructField, StructType

    bronze = contract or load_bronze_contract()
    return StructType(
        [
            StructField(
                name=col.name,
                dataType=_spark_type_for(col.raw_type),
                nullable=col.nullable,
            )
            for col in bronze.columns
        ]
    )


def build_silver_clean_schema(contract: SilverContract | None = None) -> StructType:
    """Build the explicit PySpark StructType for taxi_silver.trips_clean."""
    from pyspark.sql.types import StructField, StructType

    silver = contract or load_silver_contract()
    return StructType(
        [
            StructField(
                name=col.name,
                dataType=_spark_type_for(col.data_type),
                nullable=col.nullable,
            )
            for col in silver.clean_columns
        ]
    )


def build_silver_rejected_schema(
    contract: SilverContract | None = None,
) -> StructType:
    """Build the explicit PySpark StructType for taxi_silver.trips_rejected.

    Non-lineage trip columns are always nullable so MISSING_REQUIRED_FIELD rows
    can be quarantined without violating table nullability constraints.
    """
    from pyspark.sql.types import StructField, StructType

    silver = contract or load_silver_contract()
    fields = [
        StructField(
            name=col.name,
            dataType=_spark_type_for(col.data_type),
            nullable=col.nullable if col.lineage else True,
        )
        for col in silver.clean_columns
    ]
    fields.extend(
        StructField(
            name=col.name,
            dataType=_spark_type_for(col.data_type),
            nullable=col.nullable,
        )
        for col in silver.rejected_additional_columns
    )
    return StructType(fields)


def gold_fact_column_names(contract: GoldContract | None = None) -> tuple[str, ...]:
    """Return Gold fact_trips column names in contract order."""
    gold = contract or load_gold_contract()
    return gold.fact_column_names()


def gold_dimension_column_names(
    dim_name: str,
    contract: GoldContract | None = None,
) -> tuple[str, ...]:
    """Return ordered column names for a named Gold dimension table."""
    gold = contract or load_gold_contract()
    return gold.dimensions[dim_name].column_names()


def build_gold_fact_schema(contract: GoldContract | None = None) -> StructType:
    """Build the explicit PySpark StructType for taxi_gold.fact_trips."""
    from pyspark.sql.types import StructField, StructType

    gold = contract or load_gold_contract()
    return StructType(
        [
            StructField(
                name=col.name,
                dataType=_spark_type_for(col.data_type),
                nullable=col.nullable,
            )
            for col in gold.fact_columns
        ]
    )


def build_gold_dimension_schema(
    dim_name: str,
    contract: GoldContract | None = None,
) -> StructType:
    """Build the explicit PySpark StructType for a named Gold dimension table."""
    from pyspark.sql.types import StructField, StructType

    gold = contract or load_gold_contract()
    dim = gold.dimensions[dim_name]
    return StructType(
        [
            StructField(
                name=col.name,
                dataType=_spark_type_for(col.data_type),
                nullable=col.nullable,
            )
            for col in dim.columns
        ]
    )
