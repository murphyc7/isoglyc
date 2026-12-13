"""Canonical table schemas and builders.

ADR-0006 puts the table backend (pandas) behind this module, so swapping it later means
changing this file and ``dataset.py`` only. All tables share the first two columns:

* ``utc``: timezone-aware UTC instants, sorted ascending
* ``offset_minutes``: the recording clock's UTC offset in minutes (integer)

Extra columns are allowed and preserved.
"""

from collections.abc import Iterable

import pandas as pd

from isoglyc.core.errors import SchemaError
from isoglyc.core.timestamps import Timestamp
from isoglyc.datamodel.provenance import Provenance

GLUCOSE_COLUMNS = ("utc", "offset_minutes", "glucose_mgdl", "session_id")
INSULIN_COLUMNS = ("utc", "offset_minutes", "units", "kind", "provenance")
CARBS_COLUMNS = ("utc", "offset_minutes", "grams")

# "basal_delivery" rows are the small automatic amounts a pump delivers each cycle, in units.
INSULIN_KINDS = ("bolus", "basal_delivery", "basal_injection")


def _check_common(df: pd.DataFrame, name: str, columns: tuple[str, ...]) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise SchemaError(f"{name} table is missing columns: {missing}")
    utc_dtype = df["utc"].dtype
    if not (isinstance(utc_dtype, pd.DatetimeTZDtype) and str(utc_dtype.tz) == "UTC"):
        raise SchemaError(f"{name}.utc must be timezone-aware UTC, got {utc_dtype}")
    if not pd.api.types.is_integer_dtype(df["offset_minutes"]):
        raise SchemaError(f"{name}.offset_minutes must be an integer column")
    if df[list(columns)].isna().any().any():
        raise SchemaError(f"{name} table has missing values in required columns")
    if not df["utc"].is_monotonic_increasing:
        raise SchemaError(f"{name} table must be sorted by utc")


def _check_nonnegative_finite(df: pd.DataFrame, name: str, column: str, *, strict: bool) -> None:
    values = df[column]
    if not pd.api.types.is_numeric_dtype(values):
        raise SchemaError(f"{name}.{column} must be numeric")
    above_floor = values > 0 if strict else values >= 0
    if not (above_floor & (values < float("inf"))).all():
        bound = "positive" if strict else "non-negative"
        raise SchemaError(f"{name}.{column} must be {bound} and finite")


def validate_glucose(df: pd.DataFrame) -> None:
    """Raise ``SchemaError`` unless ``df`` is a valid glucose table (mg/dL, one row per reading)."""
    _check_common(df, "glucose", GLUCOSE_COLUMNS)
    _check_nonnegative_finite(df, "glucose", "glucose_mgdl", strict=True)
    # An empty object column has no strings to inspect, so it is accepted.
    if len(df) and not pd.api.types.is_string_dtype(df["session_id"]):
        raise SchemaError("glucose.session_id must be a string column")
    if df.duplicated(subset=["session_id", "utc"]).any():
        raise SchemaError("glucose table has duplicate (session_id, utc) rows")


def validate_insulin(df: pd.DataFrame) -> None:
    """Raise ``SchemaError`` unless ``df`` is a valid insulin table (units of insulin)."""
    _check_common(df, "insulin", INSULIN_COLUMNS)
    _check_nonnegative_finite(df, "insulin", "units", strict=False)
    bad_kinds = set(df["kind"].unique()) - set(INSULIN_KINDS)
    if bad_kinds:
        raise SchemaError(f"insulin.kind has unknown values: {sorted(bad_kinds)}")
    bad_provenance = set(df["provenance"].unique()) - {p.value for p in Provenance}
    if bad_provenance:
        raise SchemaError(f"insulin.provenance has unknown values: {sorted(bad_provenance)}")


def validate_carbs(df: pd.DataFrame) -> None:
    """Raise ``SchemaError`` unless ``df`` is a valid carbohydrate table (grams)."""
    _check_common(df, "carbs", CARBS_COLUMNS)
    _check_nonnegative_finite(df, "carbs", "grams", strict=False)


def _time_columns(stamps: list[Timestamp]) -> dict[str, object]:
    return {
        "utc": pd.to_datetime([t.utc for t in stamps], utc=True),
        "offset_minutes": pd.array([t.offset_minutes for t in stamps], dtype="int16"),
    }


def make_glucose_table(
    readings: Iterable[tuple[Timestamp, float]], session_id: str
) -> pd.DataFrame:
    """Build a glucose table (mg/dL) for one session. Rows are sorted by time."""
    rows = sorted(readings, key=lambda r: r[0])
    return pd.DataFrame(
        {
            **_time_columns([t for t, _ in rows]),
            "glucose_mgdl": pd.array([v for _, v in rows], dtype="float64"),
            "session_id": pd.array([session_id] * len(rows), dtype="string"),
        }
    )


def make_insulin_table(rows: Iterable[tuple[Timestamp, float, str, Provenance]]) -> pd.DataFrame:
    """Build an insulin table from (time, units, kind, provenance) tuples."""
    ordered = sorted(rows, key=lambda r: r[0])
    return pd.DataFrame(
        {
            **_time_columns([r[0] for r in ordered]),
            "units": pd.array([r[1] for r in ordered], dtype="float64"),
            "kind": pd.array([r[2] for r in ordered], dtype="string"),
            "provenance": pd.array([r[3].value for r in ordered], dtype="string"),
        }
    )


def make_carbs_table(rows: Iterable[tuple[Timestamp, float]]) -> pd.DataFrame:
    """Build a carbohydrate table from (time, grams) tuples."""
    ordered = sorted(rows, key=lambda r: r[0])
    return pd.DataFrame(
        {
            **_time_columns([t for t, _ in ordered]),
            "grams": pd.array([g for _, g in ordered], dtype="float64"),
        }
    )
