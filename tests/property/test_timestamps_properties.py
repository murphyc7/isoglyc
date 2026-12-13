from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from hypothesis import assume, given
from hypothesis import strategies as st

from isoglyc.core.errors import TimeError
from isoglyc.core.timestamps import Timestamp

offsets = st.integers(min_value=-23 * 60, max_value=23 * 60)
instants = st.datetimes(
    min_value=datetime(2000, 1, 1), max_value=datetime(2100, 1, 1), timezones=st.just(UTC)
)
timestamps = st.builds(Timestamp, utc=instants, offset_minutes=offsets)
local_times = st.datetimes(min_value=datetime(2015, 1, 1), max_value=datetime(2035, 1, 1))
zones = st.sampled_from([ZoneInfo("Europe/London"), ZoneInfo("America/New_York")])


@given(timestamps)
def test_iso_round_trip_preserves_instant_and_offset(ts: Timestamp) -> None:
    back = Timestamp.from_iso(ts.isoformat())
    assert back == ts
    assert back.offset_minutes == ts.offset_minutes


@given(timestamps)
def test_local_view_is_the_same_instant(ts: Timestamp) -> None:
    assert ts.to_local().astimezone(UTC) == ts.utc


@given(timestamps, timestamps)
def test_ordering_follows_the_instant(a: Timestamp, b: Timestamp) -> None:
    assert (a < b) == (a.utc < b.utc)
    assert (a == b) == (a.utc == b.utc)


@given(instants, offsets)
def test_from_aware_reads_the_offset_it_is_given(utc: datetime, minutes: int) -> None:
    aware = utc.astimezone(timezone(timedelta(minutes=minutes)))
    ts = Timestamp.from_aware(aware)
    assert ts.utc == utc
    assert ts.offset_minutes == minutes


@given(local_times, zones, st.sampled_from([None, 0, 1]))
def test_wall_clock_survives_from_local(local: datetime, zone: ZoneInfo, fold: int | None) -> None:
    try:
        ts = Timestamp.from_local(local, zone, fold=fold)
    except TimeError:
        assume(False)
    assert ts.to_local().replace(tzinfo=None) == local
