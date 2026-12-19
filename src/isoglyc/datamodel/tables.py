"""Canonical table schemas and builders (ADR-0006).

ADR-0006 puts the table backend (pandas) behind this module, so swapping it later means
changing this file and ``dataset.py`` only. All tables share the first two columns:

* ``utc``: timezone-aware UTC instants, sorted ascending
* ``offset_minutes``: the recording clock's UTC offset in minutes (integer)

Extra columns are allowed and preserved. Each table says what one row means, because the
tables are not interchangeable: a basal schedule row is a programmed rate, never delivered
insulin, and an automatic insulin row is a daily total, never a time-resolved delivery.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

import pandas as pd

from isoglyc.core.errors import SchemaError
from isoglyc.core.timestamps import Timestamp
from isoglyc.datamodel.provenance import Provenance

GLUCOSE_COLUMNS = ("utc", "offset_minutes", "glucose_mgdl", "session_id")
BOLUS_COLUMNS = (
    "utc",
    "offset_minutes",
    "units_requested",
    "units_delivered",
    "source",
    "provenance",
    "status",
)
CARBS_COLUMNS = ("utc", "offset_minutes", "grams")
BASAL_SCHEDULE_COLUMNS = ("utc", "offset_minutes", "rate_u_per_h")
AUTO_INSULIN_DAILY_COLUMNS = ("utc", "offset_minutes", "local_date", "units")


class BolusStatus(StrEnum):
    """What became of a requested bolus."""

    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    NOT_DELIVERED = "not_delivered"


def _check_common(
    df: pd.DataFrame, name: str, columns: tuple[str, ...], nullable: tuple[str, ...] = ()
) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise SchemaError(f"{name} table is missing columns: {missing}")
    utc_dtype = df["utc"].dtype
    if not (isinstance(utc_dtype, pd.DatetimeTZDtype) and str(utc_dtype.tz) == "UTC"):
        raise SchemaError(f"{name}.utc must be timezone-aware UTC, got {utc_dtype}")
    if not pd.api.types.is_integer_dtype(df["offset_minutes"]):
        raise SchemaError(f"{name}.offset_minutes must be an integer column")
    required = [c for c in columns if c not in nullable]
    if df[required].isna().any().any():
        raise SchemaError(f"{name} table has missing values in required columns")
    if not df["utc"].is_monotonic_increasing:
        raise SchemaError(f"{name} table must be sorted by utc")


def _check_numbers(df: pd.DataFrame, name: str, column: str, *, strict: bool = False) -> None:
    """Non-null values must be finite and non-negative (positive when ``strict``)."""
    values = df[column]
    if not pd.api.types.is_numeric_dtype(values):
        raise SchemaError(f"{name}.{column} must be numeric")
    present = values.dropna()
    above_floor = present > 0 if strict else present >= 0
    if not (above_floor & (present < float("inf"))).all():
        bound = "positive" if strict else "non-negative"
        raise SchemaError(f"{name}.{column} must be {bound} and finite")


def _check_strings(df: pd.DataFrame, name: str, column: str) -> None:
    # An empty object column has no strings to inspect, so it is accepted.
    if len(df) and not pd.api.types.is_string_dtype(df[column]):
        raise SchemaError(f"{name}.{column} must be a string column")


def _check_values(df: pd.DataFrame, name: str, column: str, allowed: set[str]) -> None:
    _check_strings(df, name, column)
    bad = set(df[column].dropna().unique()) - allowed
    if bad:
        raise SchemaError(f"{name}.{column} has unknown values: {sorted(bad)}")


def validate_glucose(df: pd.DataFrame) -> None:
    """Raise ``SchemaError`` unless ``df`` is a valid glucose table (mg/dL, one row per reading)."""
    _check_common(df, "glucose", GLUCOSE_COLUMNS)
    _check_numbers(df, "glucose", "glucose_mgdl", strict=True)
    _check_strings(df, "glucose", "session_id")
    if df.duplicated(subset=["session_id", "utc"]).any():
        raise SchemaError("glucose table has duplicate (session_id, utc) rows")


def validate_boluses(df: pd.DataFrame) -> None:
    """Raise ``SchemaError`` unless ``df`` is a valid bolus table.

    One row is one bolus, timed at the request. ``units_delivered`` is empty when the pump
    reports no delivered amount, which is only allowed for cancelled or undelivered boluses.
    """
    _check_common(df, "boluses", BOLUS_COLUMNS, nullable=("units_delivered",))
    _check_numbers(df, "boluses", "units_requested")
    _check_numbers(df, "boluses", "units_delivered")
    _check_strings(df, "boluses", "source")
    _check_values(df, "boluses", "provenance", {p.value for p in Provenance})
    _check_values(df, "boluses", "status", {s.value for s in BolusStatus})
    delivered = df["status"] == BolusStatus.DELIVERED.value
    if df.loc[delivered, "units_delivered"].isna().any():
        raise SchemaError("boluses.units_delivered is required when status is delivered")


def validate_carbs(df: pd.DataFrame) -> None:
    """Raise ``SchemaError`` unless ``df`` is a valid carbohydrate table (grams)."""
    _check_common(df, "carbs", CARBS_COLUMNS)
    _check_numbers(df, "carbs", "grams")


def validate_basal_schedule(df: pd.DataFrame) -> None:
    """Raise ``SchemaError`` unless ``df`` is a valid basal schedule table.

    Each row is a programmed rate (U/h) that starts at ``utc``. It is not delivered insulin.
    """
    _check_common(df, "basal_schedule", BASAL_SCHEDULE_COLUMNS)
    _check_numbers(df, "basal_schedule", "rate_u_per_h")


def validate_auto_insulin_daily(df: pd.DataFrame) -> None:
    """Raise ``SchemaError`` unless ``df`` is a valid daily automatic insulin table.

    One row per local date holds the day's total in units. It is not time-resolved.
    """
    _check_common(df, "auto_insulin_daily", AUTO_INSULIN_DAILY_COLUMNS)
    _check_numbers(df, "auto_insulin_daily", "units")
    _check_strings(df, "auto_insulin_daily", "local_date")
    for value in df["local_date"]:
        _require_iso_date(value)
    if df["local_date"].duplicated().any():
        raise SchemaError("auto_insulin_daily has more than one row for a local_date")


def _require_iso_date(value: str) -> None:
    try:
        ok = date.fromisoformat(value).isoformat() == value
    except ValueError:
        ok = False
    if not ok:
        raise SchemaError(f"auto_insulin_daily.local_date must be YYYY-MM-DD, got {value!r}")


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


@dataclass(frozen=True, slots=True)
class BolusRecord:
    """One bolus as the importer understood it. ``time`` is when it was requested."""

    time: Timestamp
    units_requested: float
    units_delivered: float | None
    source: str
    provenance: Provenance
    status: BolusStatus


def make_boluses_table(records: Iterable[BolusRecord]) -> pd.DataFrame:
    """Build a bolus table. Rows are sorted by request time."""
    ordered = sorted(records, key=lambda r: r.time)
    return pd.DataFrame(
        {
            **_time_columns([r.time for r in ordered]),
            "units_requested": pd.array([r.units_requested for r in ordered], dtype="float64"),
            "units_delivered": pd.array([r.units_delivered for r in ordered], dtype="Float64"),
            "source": pd.array([r.source for r in ordered], dtype="string"),
            "provenance": pd.array([r.provenance.value for r in ordered], dtype="string"),
            "status": pd.array([r.status.value for r in ordered], dtype="string"),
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


def make_basal_schedule_table(rows: Iterable[tuple[Timestamp, float]]) -> pd.DataFrame:
    """Build a basal schedule table from (time the rate starts, U/h) tuples."""
    ordered = sorted(rows, key=lambda r: r[0])
    return pd.DataFrame(
        {
            **_time_columns([t for t, _ in ordered]),
            "rate_u_per_h": pd.array([r for _, r in ordered], dtype="float64"),
        }
    )


def make_auto_insulin_daily_table(rows: Iterable[tuple[Timestamp, str, float]]) -> pd.DataFrame:
    """Build a daily automatic insulin table from (time, local ISO date, units) tuples."""
    ordered = sorted(rows, key=lambda r: r[0])
    return pd.DataFrame(
        {
            **_time_columns([t for t, _, _ in ordered]),
            "local_date": pd.array([d for _, d, _ in ordered], dtype="string"),
            "units": pd.array([u for _, _, u in ordered], dtype="float64"),
        }
    )
