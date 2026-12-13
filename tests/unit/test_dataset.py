import json
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pandas as pd
import pytest

from isoglyc.core.errors import SchemaError
from isoglyc.core.timestamps import Timestamp
from isoglyc.datamodel.capabilities import Capability
from isoglyc.datamodel.dataset import Dataset
from isoglyc.datamodel.provenance import Provenance
from isoglyc.datamodel.sensors import SensorSession
from isoglyc.datamodel.tables import make_carbs_table, make_glucose_table, make_insulin_table

CGM = Capability.CGM


def _glucose(t0: Timestamp, session_id: str = "s1") -> pd.DataFrame:
    stamps = [Timestamp(t0.utc + timedelta(minutes=5 * i), t0.offset_minutes) for i in range(4)]
    return make_glucose_table([(t, 100.0 + i) for i, t in enumerate(stamps)], session_id)


def _insulin(t0: Timestamp, kind: str = "bolus") -> pd.DataFrame:
    return make_insulin_table([(t0, 2.0, kind, Provenance.PUMP_MANUAL)])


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
    caps = CGM | Capability.CARBS | Capability.BOLUS_DOSES | Capability.BASAL_DELIVERY
    insulin = make_insulin_table(
        [
            (t0, 2.0, "bolus", Provenance.PUMP_MANUAL),
            (
                Timestamp(t0.utc + timedelta(minutes=5), 60),
                0.05,
                "basal_delivery",
                Provenance.PUMP_AUTO,
            ),
        ]
    )
    carbs = make_carbs_table([(t0, 45.0)])
    original = _make(session, t0, capabilities=caps, insulin=insulin, carbs=carbs)

    text = json.dumps(original.manifest())
    rebuilt = Dataset.from_manifest(
        json.loads(text), glucose=original.glucose, insulin=insulin, carbs=carbs
    )
    assert rebuilt.manifest() == original.manifest()
    assert rebuilt.sessions == original.sessions
    assert rebuilt.capabilities is caps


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


def test_unsupported_capabilities_are_rejected(session: SensorSession, t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="not yet supported"):
        _make(session, t0, capabilities=CGM | Capability.PUMP_SETTINGS)


def test_insulin_table_and_capabilities_must_agree(session: SensorSession, t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="no insulin table"):
        _make(session, t0, capabilities=CGM | Capability.BOLUS_DOSES)
    with pytest.raises(SchemaError, match="no insulin capability"):
        _make(session, t0, insulin=_insulin(t0))
    with pytest.raises(SchemaError, match="undeclared capabilities"):
        _make(
            session,
            t0,
            capabilities=CGM | Capability.BOLUS_DOSES,
            insulin=_insulin(t0, "basal_injection"),
        )


def test_carbs_table_and_capability_must_agree(session: SensorSession, t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="no carbs table"):
        _make(session, t0, capabilities=CGM | Capability.CARBS)
    with pytest.raises(SchemaError, match="not declared"):
        _make(session, t0, carbs=make_carbs_table([(t0, 10.0)]))


def test_bad_tables_surface_as_schema_errors(session: SensorSession, t0: Timestamp) -> None:
    with pytest.raises(SchemaError, match="missing columns"):
        _make(session, t0, glucose=pd.DataFrame({"utc": []}))
    with pytest.raises(SchemaError, match="missing values"):
        _make(
            session,
            t0,
            capabilities=CGM | Capability.CARBS,
            carbs=make_carbs_table([(t0, 10.0)]).assign(grams=float("nan")),
        )


def test_manifest_checks(session: SensorSession, t0: Timestamp) -> None:
    ds = _make(session, t0)
    good = ds.manifest()
    with pytest.raises(SchemaError, match="schema_version"):
        Dataset.from_manifest({**good, "schema_version": 99}, glucose=ds.glucose)
    with pytest.raises(SchemaError, match="invalid manifest"):
        Dataset.from_manifest({k: v for k, v in good.items() if k != "source"}, glucose=ds.glucose)
    with pytest.raises(SchemaError, match="row counts"):
        Dataset.from_manifest(good, glucose=ds.glucose.iloc[:2])
    with pytest.raises(SchemaError, match="unknown capability"):
        Dataset.from_manifest({**good, "capabilities": ["NOPE"]}, glucose=ds.glucose)


def test_datasets_compare_by_identity(session: SensorSession, t0: Timestamp) -> None:
    a, b = _make(session, t0), _make(session, t0)
    assert a != b
    assert replace(a, source="other").source == "other"
