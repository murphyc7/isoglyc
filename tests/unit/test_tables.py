from datetime import timedelta

import pandas as pd
import pytest

from isoglyc.core.errors import SchemaError
from isoglyc.core.timestamps import Timestamp
from isoglyc.datamodel.provenance import Provenance
from isoglyc.datamodel.tables import (
    BolusRecord,
    BolusStatus,
    make_auto_insulin_daily_table,
    make_basal_schedule_table,
    make_boluses_table,
    make_carbs_table,
    make_glucose_table,
    validate_auto_insulin_daily,
    validate_basal_schedule,
    validate_boluses,
    validate_carbs,
    validate_glucose,
)


def _glucose(t0: Timestamp, n: int = 3) -> pd.DataFrame:
    readings = [
        (Timestamp(t0.utc + timedelta(minutes=5 * i), t0.offset_minutes), 5.0 + i) for i in range(n)
    ]
    return make_glucose_table([(t, v * 18.0156) for t, v in readings], "s1")


def _bolus(
    t: Timestamp,
    *,
    requested: float = 2.0,
    delivered: float | None = 2.0,
    status: BolusStatus = BolusStatus.DELIVERED,
) -> BolusRecord:
    return BolusRecord(t, requested, delivered, "bolus_wizard", Provenance.PUMP_MANUAL, status)


def _daily(t0: Timestamp, *dates: str) -> pd.DataFrame:
    rows = [
        (Timestamp(t0.utc + timedelta(days=i), t0.offset_minutes), d, 20.0 + i)
        for i, d in enumerate(dates)
    ]
    return make_auto_insulin_daily_table(rows)


# ---------------------------------------------------------------- builders and empties


def test_builders_produce_valid_tables(t0: Timestamp) -> None:
    validate_glucose(_glucose(t0))
    validate_boluses(make_boluses_table([_bolus(t0)]))
    validate_carbs(make_carbs_table([(t0, 40.0)]))
    validate_basal_schedule(make_basal_schedule_table([(t0, 0.85)]))
    validate_auto_insulin_daily(_daily(t0, "2026-06-01", "2026-06-02"))


def test_empty_tables_are_valid() -> None:
    validate_glucose(make_glucose_table([], "s1"))
    validate_boluses(make_boluses_table([]))
    validate_carbs(make_carbs_table([]))
    validate_basal_schedule(make_basal_schedule_table([]))
    validate_auto_insulin_daily(make_auto_insulin_daily_table([]))


def test_builders_sort_by_time(t0: Timestamp) -> None:
    later = Timestamp(t0.utc + timedelta(minutes=5))
    table = make_glucose_table([(later, 7.0), (t0, 6.0)], "s1")
    assert table["glucose_mgdl"].tolist() == [6.0, 7.0]
    validate_glucose(table)
    boluses = make_boluses_table([_bolus(later, requested=3.0), _bolus(t0, requested=1.0)])
    assert boluses["units_requested"].tolist() == [1.0, 3.0]
    schedule = make_basal_schedule_table([(later, 1.0), (t0, 0.5)])
    assert schedule["rate_u_per_h"].tolist() == [0.5, 1.0]
    validate_basal_schedule(schedule)


# --------------------------------------------------------------- shared column rules


def test_missing_column_is_reported(t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="missing columns"):
        validate_glucose(_glucose(t0).drop(columns=["session_id"]))


def test_extra_columns_are_allowed(t0: Timestamp) -> None:
    validate_glucose(_glucose(t0).assign(source_row=[1, 2, 3]))


def test_utc_column_must_be_aware_and_utc(t0: Timestamp) -> None:
    df = _glucose(t0)
    with pytest.raises(SchemaError, match="timezone-aware UTC"):
        validate_glucose(df.assign(utc=df["utc"].dt.tz_localize(None)))
    with pytest.raises(SchemaError, match="timezone-aware UTC"):
        validate_glucose(df.assign(utc=df["utc"].dt.tz_convert("Europe/London")))


def test_offset_column_must_be_integer(t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="integer"):
        validate_glucose(_glucose(t0).assign(offset_minutes=60.5))


def test_missing_values_are_rejected(t0: Timestamp) -> None:
    df = _glucose(t0)
    df.loc[1, "glucose_mgdl"] = float("nan")
    with pytest.raises(SchemaError, match="missing values"):
        validate_glucose(df)


def test_rows_must_be_sorted(t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="sorted"):
        validate_glucose(_glucose(t0).iloc[::-1])


# ----------------------------------------------------------------------------- glucose


@pytest.mark.parametrize("bad", [0.0, -1.0, float("inf")])
def test_glucose_must_be_positive_and_finite(t0: Timestamp, bad: float) -> None:
    with pytest.raises(SchemaError, match="positive and finite"):
        validate_glucose(_glucose(t0).assign(glucose_mgdl=[100.0, bad, 100.0]))


def test_glucose_must_be_numeric_and_session_a_string(t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="numeric"):
        validate_glucose(_glucose(t0).assign(glucose_mgdl=["a", "b", "c"]))
    with pytest.raises(SchemaError, match="string column"):
        validate_glucose(_glucose(t0).assign(session_id=[1, 2, 3]))


def test_duplicate_readings_are_rejected(t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="duplicate"):
        validate_glucose(make_glucose_table([(t0, 100.0), (t0, 101.0)], "s1"))


# ----------------------------------------------------------------------------- boluses


def test_bolus_without_a_delivered_amount_is_valid_unless_delivered(t0: Timestamp) -> None:
    cancelled = _bolus(t0, delivered=None, status=BolusStatus.CANCELLED)
    table = make_boluses_table([cancelled])
    assert table["units_delivered"].isna().all()
    validate_boluses(table)
    with pytest.raises(SchemaError, match="required when status is delivered"):
        validate_boluses(make_boluses_table([_bolus(t0, delivered=None)]))


def test_bolus_zero_units_are_valid_and_negative_are_not(t0: Timestamp) -> None:
    validate_boluses(make_boluses_table([_bolus(t0, requested=0.0, delivered=0.0)]))
    with pytest.raises(SchemaError, match="non-negative"):
        validate_boluses(make_boluses_table([_bolus(t0, requested=-1.0)]))
    with pytest.raises(SchemaError, match="non-negative"):
        validate_boluses(make_boluses_table([_bolus(t0, delivered=-0.5)]))


def test_bolus_requested_units_are_required(t0: Timestamp) -> None:
    table = make_boluses_table([_bolus(t0)])
    table.loc[0, "units_requested"] = float("nan")
    with pytest.raises(SchemaError, match="missing values"):
        validate_boluses(table)


def test_bolus_categories_are_checked(t0: Timestamp) -> None:
    table = make_boluses_table([_bolus(t0)])
    with pytest.raises(SchemaError, match="provenance has unknown values"):
        validate_boluses(table.assign(provenance="guess"))
    with pytest.raises(SchemaError, match="status has unknown values"):
        validate_boluses(table.assign(status="vanished"))
    with pytest.raises(SchemaError, match="string column"):
        validate_boluses(table.assign(source=[1]))


# ---------------------------------------------------------------- carbs, basal, daily


def test_zero_grams_are_valid_and_negative_are_not(t0: Timestamp) -> None:
    validate_carbs(make_carbs_table([(t0, 0.0)]))
    with pytest.raises(SchemaError, match="non-negative"):
        validate_carbs(make_carbs_table([(t0, -5.0)]))


def test_basal_schedule_allows_zero_rate_but_not_negative(t0: Timestamp) -> None:
    validate_basal_schedule(make_basal_schedule_table([(t0, 0.0)]))
    with pytest.raises(SchemaError, match="non-negative"):
        validate_basal_schedule(make_basal_schedule_table([(t0, -0.1)]))


def test_basal_schedule_has_no_delivered_units_column(t0: Timestamp) -> None:
    """A programmed rate must not be mistaken for delivered insulin (hazard log)."""
    assert "units" not in make_basal_schedule_table([(t0, 0.85)]).columns


def test_daily_totals_need_unique_iso_dates(t0: Timestamp) -> None:
    validate_auto_insulin_daily(_daily(t0, "2026-02-28"))
    with pytest.raises(SchemaError, match="more than one row"):
        validate_auto_insulin_daily(_daily(t0, "2026-06-01", "2026-06-01"))
    for bad in ("2026-13-01", "20260601", "2026/06/01", "2026-6-1", "tomorrow"):
        with pytest.raises(SchemaError, match="YYYY-MM-DD"):
            validate_auto_insulin_daily(_daily(t0, bad))


def test_daily_totals_must_be_non_negative_with_string_dates(t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="non-negative"):
        validate_auto_insulin_daily(_daily(t0, "2026-06-01").assign(units=-1.0))
    with pytest.raises(SchemaError, match="string column"):
        validate_auto_insulin_daily(_daily(t0, "2026-06-01").assign(local_date=[20260601]))
