from datetime import timedelta

import pandas as pd
import pytest

from isoglyc.core.errors import SchemaError
from isoglyc.core.timestamps import Timestamp
from isoglyc.datamodel.provenance import Provenance
from isoglyc.datamodel.tables import (
    make_carbs_table,
    make_glucose_table,
    make_insulin_table,
    validate_carbs,
    validate_glucose,
    validate_insulin,
)


def _glucose(t0: Timestamp, n: int = 3) -> pd.DataFrame:
    readings = [
        (Timestamp(t0.utc + timedelta(minutes=5 * i), t0.offset_minutes), 5.0 + i) for i in range(n)
    ]
    return make_glucose_table([(t, v * 18.0156) for t, v in readings], "s1")


def test_builders_produce_valid_tables(t0: Timestamp) -> None:
    validate_glucose(_glucose(t0))
    validate_insulin(make_insulin_table([(t0, 1.5, "bolus", Provenance.PUMP_MANUAL)]))
    validate_carbs(make_carbs_table([(t0, 40.0)]))


def test_empty_tables_are_valid() -> None:
    validate_glucose(make_glucose_table([], "s1"))
    validate_insulin(make_insulin_table([]))
    validate_carbs(make_carbs_table([]))


def test_builders_sort_by_time(t0: Timestamp) -> None:
    later = Timestamp(t0.utc + timedelta(minutes=5))
    table = make_glucose_table([(later, 7.0), (t0, 6.0)], "s1")
    assert table["glucose_mgdl"].tolist() == [6.0, 7.0]
    validate_glucose(table)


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


def test_insulin_rules(t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="unknown values"):
        validate_insulin(make_insulin_table([(t0, 1.0, "magic", Provenance.PUMP_AUTO)]))
    bad = make_insulin_table([(t0, 1.0, "bolus", Provenance.PUMP_AUTO)]).assign(provenance="guess")
    with pytest.raises(SchemaError, match="provenance"):
        validate_insulin(bad)
    with pytest.raises(SchemaError, match="non-negative"):
        validate_insulin(make_insulin_table([(t0, -1.0, "bolus", Provenance.PUMP_AUTO)]))


def test_zero_units_and_zero_grams_are_valid(t0: Timestamp) -> None:
    validate_insulin(make_insulin_table([(t0, 0.0, "basal_delivery", Provenance.PUMP_AUTO)]))
    validate_carbs(make_carbs_table([(t0, 0.0)]))


def test_negative_grams_are_rejected(t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="non-negative"):
        validate_carbs(make_carbs_table([(t0, -5.0)]))
