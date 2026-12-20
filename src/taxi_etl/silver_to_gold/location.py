"""Deterministic ~500m arithmetic NYC grid for taxi_gold.dim_location."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from taxi_etl.common.contracts import GoldContract, load_gold_contract
from taxi_etl.common.schemas import build_gold_dimension_schema

if TYPE_CHECKING:
    from pyspark.sql import Column, DataFrame, SparkSession

# NYC bounding box aligned with contracts/silver/trips_v1.yaml
NYC_LAT_MIN = 40.5
NYC_LAT_MAX = 41.0
NYC_LON_MIN = -74.5
NYC_LON_MAX = -72.5

# At ~40.75N:
#   0.0045 deg lat ~= 500.1 m
#   0.0060 deg lon ~= 506.0 m
GRID_LAT_STEP = 0.0045
GRID_LON_STEP = 0.0060
LON_CELL_STRIDE = 10_000


def compute_location_key(
    latitude: float | None,
    longitude: float | None,
    *,
    unknown_key: int = -1,
) -> int:
    """Map a (lat, lon) coordinate to its deterministic 500m grid location_key."""
    if latitude is None or longitude is None:
        return unknown_key
    if math.isnan(latitude) or math.isnan(longitude):
        return unknown_key
    if not (NYC_LAT_MIN <= latitude <= NYC_LAT_MAX):
        return unknown_key
    if not (NYC_LON_MIN <= longitude <= NYC_LON_MAX):
        return unknown_key

    lat_cell = math.floor((latitude - NYC_LAT_MIN) / GRID_LAT_STEP)
    lon_cell = math.floor((longitude - NYC_LON_MIN) / GRID_LON_STEP)
    return int(lat_cell * LON_CELL_STRIDE + lon_cell)


def compute_grid_center(
    location_key: int,
    *,
    unknown_key: int = -1,
) -> tuple[float | None, float | None]:
    """Return the (grid_lat, grid_lon) cell center for a location_key."""
    if location_key == unknown_key or location_key < 0:
        return (None, None)
    lat_cell, lon_cell = divmod(location_key, LON_CELL_STRIDE)
    grid_lat = round(NYC_LAT_MIN + (lat_cell + 0.5) * GRID_LAT_STEP, 6)
    grid_lon = round(NYC_LON_MIN + (lon_cell + 0.5) * GRID_LON_STEP, 6)
    return (grid_lat, grid_lon)


def location_key_expr(
    lat_col: str,
    lon_col: str,
    *,
    unknown_key: int = -1,
) -> Column:
    """Spark SQL Column expression computing the deterministic 500m location_key."""
    import pyspark.sql.functions as F

    lat = F.col(lat_col).cast("double")
    lon = F.col(lon_col).cast("double")
    in_bounds = (
        lat.isNotNull()
        & lon.isNotNull()
        & ~F.isnan(lat)
        & ~F.isnan(lon)
        & (lat >= F.lit(NYC_LAT_MIN))
        & (lat <= F.lit(NYC_LAT_MAX))
        & (lon >= F.lit(NYC_LON_MIN))
        & (lon <= F.lit(NYC_LON_MAX))
    )
    lat_cell = F.floor((lat - F.lit(NYC_LAT_MIN)) / F.lit(GRID_LAT_STEP)).cast("bigint")
    lon_cell = F.floor((lon - F.lit(NYC_LON_MIN)) / F.lit(GRID_LON_STEP)).cast("bigint")
    computed = lat_cell * F.lit(LON_CELL_STRIDE) + lon_cell
    return F.when(in_bounds, computed).otherwise(F.lit(unknown_key).cast("bigint"))


def build_dim_location_df(
    spark: SparkSession,
    fact_or_keys_df: DataFrame,
    *,
    include_unknown_row: bool = True,
    contract: GoldContract | None = None,
) -> DataFrame:
    """Build taxi_gold.dim_location rows from pickup/dropoff coordinates or keys.

    Accepts a DataFrame with either ``(pickup_location_key, dropoff_location_key)``
    or raw ``(pickup_latitude, pickup_longitude, dropoff_latitude, dropoff_longitude)``.
    """
    import pyspark.sql.functions as F

    gold = contract or load_gold_contract()
    unknown_key = gold.unknown_member_key
    schema = build_gold_dimension_schema("dim_location", contract=gold)
    cols = set(fact_or_keys_df.columns)

    if {"pickup_location_key", "dropoff_location_key"}.issubset(cols):
        pu_keys = fact_or_keys_df.select(
            F.col("pickup_location_key").cast("bigint").alias("location_key")
        )
        do_keys = fact_or_keys_df.select(
            F.col("dropoff_location_key").cast("bigint").alias("location_key")
        )
    elif {
        "pickup_latitude",
        "pickup_longitude",
        "dropoff_latitude",
        "dropoff_longitude",
    }.issubset(cols):
        pu_keys = fact_or_keys_df.select(
            location_key_expr(
                "pickup_latitude", "pickup_longitude", unknown_key=unknown_key
            ).alias("location_key")
        )
        do_keys = fact_or_keys_df.select(
            location_key_expr(
                "dropoff_latitude", "dropoff_longitude", unknown_key=unknown_key
            ).alias("location_key")
        )
    else:
        raise ValueError(
            "Input DataFrame must contain pickup/dropoff location_key "
            "or lat/lon columns"
        )

    valid_keys = (
        pu_keys.union(do_keys)
        .filter(F.col("location_key").isNotNull() & (F.col("location_key") >= F.lit(0)))
        .distinct()
    )

    lat_cell = F.floor(F.col("location_key") / F.lit(LON_CELL_STRIDE))
    lon_cell = F.col("location_key") % F.lit(LON_CELL_STRIDE)
    grid_df = valid_keys.select(
        F.col("location_key").cast("bigint").alias("location_key"),
        F.round(
            F.lit(NYC_LAT_MIN)
            + (lat_cell.cast("double") + F.lit(0.5)) * F.lit(GRID_LAT_STEP),
            6,
        ).alias("grid_lat"),
        F.round(
            F.lit(NYC_LON_MIN)
            + (lon_cell.cast("double") + F.lit(0.5)) * F.lit(GRID_LON_STEP),
            6,
        ).alias("grid_lon"),
        F.lit(None).cast("string").alias("zone_name"),
        F.lit(None).cast("string").alias("borough"),
    )

    if not include_unknown_row:
        return grid_df

    unknown_df = spark.createDataFrame(
        [(unknown_key, None, None, "Unknown", "Unknown")],
        schema=schema,
    )
    return unknown_df.unionByName(grid_df)
