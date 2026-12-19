import json
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pandas as pd
import pytest

from isoglyc.core.errors import SchemaError
from isoglyc.core.timestamps import Timestamp
from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.dataset import SCHEMA_VERSION, Dataset
from isoglyc.datamodel.provenance import Provenance
from isoglyc.datamodel.sensors import SensorSession
from isoglyc.datamodel.tables import (
    BolusRecord,
    BolusStatus,
    make_auto_insulin_daily_table,
    make_basal_schedule_table,
    make_boluses_table,
    make_carbs_table,
    make_glucose_table,
)

CGM = Capability.CGM


def _glucose(t0: Timestamp, session_id: str = "s1") -> pd.DataFrame:
    stamps = [Timestamp(t0.utc + timedelta(minutes=5 * i), t0.offset_minutes) for i in range(4)]
    return make_glucose_table([(t, 100.0 + i) for i, t in enumerate(stamps)], session_id)


def _boluses(t0: Timestamp) -> pd.DataFrame:
    record = BolusRecord(
        t0, 2.0, 2.0, "bolus_wizard", Provenance.PUMP_MANUAL, BolusStatus.DELIVERED
    )
    return make_boluses_table([record])


#: capability, field name, table builder. Drives the generic checks below.
_OPTIONAL: tuple[tuple[Capability, str, Any], ...] = (
    (Capability.BOLUS_DOSES, "boluses", _boluses),
    (Capability.CARBS, "carbs", lambda t0: make_carbs_table([(t0, 45.0)])),
    (
        Capability.BASAL_SCHEDULE,
        "basal_schedule",
        lambda t0: make_basal_schedule_table([(t0, 0.9)]),
    ),
    (
        Capability.AUTO_INSULIN_DAILY,
        "auto_insulin_daily",
        lambda t0: make_auto_insulin_daily_table([(t0, "2026-06-01", 21.5)]),
    ),
)


def _make(session: SensorSession, t0: Timestamp, **changes: Any) -> Dataset:
    fields: dict[str, Any] = {
        "dataset_id": "d1",
        "source": "test",
        "capabilities": CGM,
        "sessions": (session,),
        "glucose": _glucose(t0),
    }
    fields.update(changes)
    return Dataset(**fields)


def test_valid_dataset_and_empty_dataset(session: SensorSession, t0: Timestamp) -> None:
    assert len(_make(session, t0).glucose) == 4
    empty = _make(session, t0, glucose=make_glucose_table([], "s1"), capabilities=Capability.NONE)
    assert len(empty.glucose) == 0


def test_full_dataset_manifest_round_trip(session: SensorSession, t0: Timestamp) -> None:
    caps = CGM
    tables: dict[str, pd.DataFrame] = {}
    for capability, field, build in _OPTIONAL:
        caps |= capability
        tables[field] = build(t0)
    original = _make(session, t0, capabilities=caps, **tables)

    text = json.dumps(original.manifest())
    rebuilt = Dataset.from_manifest(json.loads(text), glucose=original.glucose, **tables)
    assert rebuilt.manifest() == original.manifest()
    assert rebuilt.sessions == original.sessions
    assert rebuilt.capabilities is caps
    assert original.manifest()["schema_version"] == SCHEMA_VERSION == 2
    assert original.manifest()["row_counts"] == {
        "glucose": 4,
        "boluses": 1,
        "carbs": 1,
        "basal_schedule": 1,
        "auto_insulin_daily": 1,
    }


def test_absent_tables_have_null_row_counts(session: SensorSession, t0: Timestamp) -> None:
    counts = _make(session, t0).manifest()["row_counts"]
    assert counts["boluses"] is None
    assert counts["auto_insulin_daily"] is None


def test_identity_validation(session: SensorSession, t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="must not be empty"):
        _make(session, t0, dataset_id="")
    with pytest.raises(SchemaError, match="unique"):
        _make(session, t0, sessions=(session, session))


def test_glucose_rows_need_a_known_session_and_the_cgm_capability(
    session: SensorSession, t0: Timestamp
) -> None:
    with pytest.raises(SchemaError, match="unknown sessions"):
        _make(session, t0, glucose=_glucose(t0, "ghost"))
    with pytest.raises(SchemaError, match="CGM capability"):
        _make(session, t0, capabilities=Capability.NONE)


@pytest.mark.parametrize(
    "capability",
    [Capability.BASAL_INJECTIONS, Capability.PUMP_SETTINGS, Capability.LOOP_STATE],
)
def test_capabilities_without_a_table_are_rejected(
    session: SensorSession, t0: Timestamp, capability: Capability
) -> None:
    with pytest.raises(SchemaError, match="not yet supported"):
        _make(session, t0, capabilities=CGM | capability)


@pytest.mark.parametrize(("capability", "field", "build"), _OPTIONAL)
def test_each_table_and_its_capability_must_agree(
    session: SensorSession, t0: Timestamp, capability: Capability, field: str, build: Any
) -> None:
    assert capability.name is not None
    with pytest.raises(SchemaError, match=f"{capability.name} declared but no {field} table"):
        _make(session, t0, capabilities=CGM | capability)
    with pytest.raises(SchemaError, match=f"{field} table given but {capability.name} not"):
        _make(session, t0, **{field: build(t0)})
    ok = _make(session, t0, capabilities=CGM | capability, **{field: build(t0)})
    assert len(getattr(ok, field)) == 1


@pytest.mark.parametrize(("capability", "field", "build"), _OPTIONAL)
def test_each_table_is_validated(
    session: SensorSession, t0: Timestamp, capability: Capability, field: str, build: Any
) -> None:
    broken = build(t0).drop(columns=["offset_minutes"])
    with pytest.raises(SchemaError, match="missing columns"):
        _make(session, t0, capabilities=CGM | capability, **{field: broken})


def test_bad_glucose_surfaces_as_a_schema_error(session: SensorSession, t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="missing columns"):
        _make(session, t0, glucose=pd.DataFrame({"utc": []}))


def test_manifest_checks(session: SensorSession, t0: Timestamp) -> None:
    ds = _make(session, t0)
    good = ds.manifest()
    with pytest.raises(SchemaError, match="schema_version"):
        Dataset.from_manifest({**good, "schema_version": 1}, glucose=ds.glucose)
    with pytest.raises(SchemaError, match="invalid manifest"):
        Dataset.from_manifest({k: v for k, v in good.items() if k != "source"}, glucose=ds.glucose)
    with pytest.raises(SchemaError, match="row counts"):
        Dataset.from_manifest(good, glucose=ds.glucose.iloc[:2])
    with pytest.raises(SchemaError, match="unknown capability"):
        Dataset.from_manifest({**good, "capabilities": ["NOPE"]}, glucose=ds.glucose)


def test_row_counts_catch_a_swapped_table(session: SensorSession, t0: Timestamp) -> None:
    caps = CGM | Capability.CARBS
    carbs = make_carbs_table([(t0, 45.0)])
    good = _make(session, t0, capabilities=caps, carbs=carbs).manifest()
    two = make_carbs_table([(t0, 45.0), (Timestamp(t0.utc + timedelta(minutes=1)), 10.0)])
    with pytest.raises(SchemaError, match="row counts"):
        Dataset.from_manifest(good, glucose=_glucose(t0), carbs=two)


def test_datasets_compare_by_identity(session: SensorSession, t0: Timestamp) -> None:
    a, b = _make(session, t0), _make(session, t0)
    assert a != b
    assert replace(a, source="other").source == "other"
