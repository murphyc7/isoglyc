import json
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from isoglyc.core.errors import SchemaError
from isoglyc.core.timestamps import Timestamp
from isoglyc.datamodel.sensors import SensorSession


def test_open_and_closed_sessions(session: SensorSession) -> None:
    assert not session.is_open
    assert replace(session, end=None).is_open


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"session_id": ""}, "session_id"),
        ({"sampling_interval": timedelta(0)}, "positive"),
        ({"warmup": timedelta(seconds=-1)}, "negative"),
        ({"sampling_interval": timedelta(seconds=300, microseconds=1)}, "whole seconds"),
    ],
)
def test_invalid_sessions_are_rejected(
    session: SensorSession, change: dict[str, Any], message: str
) -> None:
    with pytest.raises(SchemaError, match=message):
        replace(session, **change)


def test_end_before_start_is_rejected(session: SensorSession) -> None:
    early = Timestamp(session.start.utc - timedelta(seconds=1))
    with pytest.raises(SchemaError, match="before its start"):
        replace(session, end=early)


def test_dict_round_trip_keeps_offsets(session: SensorSession, t0: Timestamp) -> None:
    full = replace(
        session,
        warmup=timedelta(hours=2),
        calibrations=(Timestamp(t0.utc + timedelta(hours=3), offset_minutes=-300),),
        serial_hash="abc123",
    )
    back = SensorSession.from_dict(json.loads(json.dumps(full.to_dict())))
    assert back == full
    assert back.start.offset_minutes == 60
    assert back.calibrations[0].offset_minutes == -300
    assert back.serial_hash == "abc123"


def test_open_session_round_trip(session: SensorSession) -> None:
    open_session = replace(session, end=None)
    assert SensorSession.from_dict(open_session.to_dict()).end is None


def test_from_dict_reports_bad_records(session: SensorSession) -> None:
    good = session.to_dict()
    with pytest.raises(SchemaError, match="invalid sensor session"):
        SensorSession.from_dict({k: v for k, v in good.items() if k != "model"})
    with pytest.raises(SchemaError, match="invalid sensor session"):
        SensorSession.from_dict({**good, "original_unit": "furlongs"})
    with pytest.raises(SchemaError, match="invalid sensor session"):
        SensorSession.from_dict({**good, "start": "not a time"})
