from datetime import UTC, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

import pytest

from isoglyc.core.errors import (
    AmbiguousLocalTimeError,
    NonexistentLocalTimeError,
    TimeError,
)
from isoglyc.core.timestamps import Timestamp

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


class _NoOffset(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str | None:
        return None


def test_naive_datetime_is_rejected() -> None:
    with pytest.raises(TimeError, match="naive"):
        Timestamp(datetime(2026, 1, 1))


def test_offset_must_be_within_a_day() -> None:
    with pytest.raises(TimeError, match="outside one day"):
        Timestamp(datetime(2026, 1, 1, tzinfo=UTC), offset_minutes=24 * 60)


def test_value_is_normalised_to_utc() -> None:
    plus_five = timezone(timedelta(hours=5))
    ts = Timestamp(datetime(2026, 1, 1, 12, 0, tzinfo=plus_five))
    assert ts.utc.tzinfo is UTC
    assert ts.utc == datetime(2026, 1, 1, 7, 0, tzinfo=UTC)


def test_from_aware_keeps_the_offset() -> None:
    ts = Timestamp.from_aware(
        datetime(2026, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=-3, minutes=-30)))
    )
    assert ts.offset_minutes == -210
    assert ts.utc == datetime(2026, 1, 1, 15, 30, tzinfo=UTC)


def test_from_aware_rejects_naive_and_odd_offsets() -> None:
    with pytest.raises(TimeError, match="naive"):
        Timestamp.from_aware(datetime(2026, 1, 1))
    with pytest.raises(TimeError, match="whole number of minutes"):
        Timestamp.from_aware(datetime(2026, 1, 1, tzinfo=timezone(timedelta(seconds=30))))


def test_equality_ordering_and_hash_use_the_instant_only() -> None:
    instant = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    a, b = Timestamp(instant, 0), Timestamp(instant, 60)
    later = Timestamp(instant + timedelta(seconds=1), 0)
    assert a == b
    assert hash(a) == hash(b)
    assert a < later
    assert sorted([later, b, a])[-1] is later


def test_unique_local_time_in_summer_and_winter() -> None:
    summer = Timestamp.from_local(datetime(2026, 6, 1, 12, 0), LONDON)
    winter = Timestamp.from_local(datetime(2026, 12, 1, 12, 0), LONDON)
    assert (summer.utc.hour, summer.offset_minutes) == (11, 60)
    assert (winter.utc.hour, winter.offset_minutes) == (12, 0)


@pytest.mark.parametrize(
    ("zone", "local"),
    [
        (LONDON, datetime(2026, 10, 25, 1, 30)),
        (NEW_YORK, datetime(2026, 11, 1, 1, 30)),
    ],
)
def test_ambiguous_time_needs_a_fold(zone: ZoneInfo, local: datetime) -> None:
    with pytest.raises(AmbiguousLocalTimeError):
        Timestamp.from_local(local, zone)
    first = Timestamp.from_local(local, zone, fold=0)
    second = Timestamp.from_local(local, zone, fold=1)
    assert second.utc - first.utc == timedelta(hours=1)
    assert first.offset_minutes == second.offset_minutes + 60
    assert first.to_local().replace(tzinfo=None) == local
    assert second.to_local().replace(tzinfo=None) == local


@pytest.mark.parametrize(
    ("zone", "local"),
    [
        (LONDON, datetime(2026, 3, 29, 1, 30)),
        (NEW_YORK, datetime(2026, 3, 8, 2, 30)),
    ],
)
def test_skipped_time_is_rejected(zone: ZoneInfo, local: datetime) -> None:
    with pytest.raises(NonexistentLocalTimeError):
        Timestamp.from_local(local, zone)
    with pytest.raises(NonexistentLocalTimeError):
        Timestamp.from_local(local, zone, fold=0)


@pytest.mark.parametrize(
    "local",
    [
        datetime(2026, 10, 25, 0, 59),  # just before the ambiguous hour
        datetime(2026, 10, 25, 2, 0),  # just after it
        datetime(2026, 3, 29, 0, 59),  # just before the skipped hour
        datetime(2026, 3, 29, 2, 0),  # just after it
    ],
)
def test_times_next_to_a_clock_change_are_unambiguous(local: datetime) -> None:
    ts = Timestamp.from_local(local, LONDON)
    assert ts.to_local().replace(tzinfo=None) == local


def test_from_local_validates_its_inputs() -> None:
    with pytest.raises(TimeError, match="naive"):
        Timestamp.from_local(datetime(2026, 6, 1, tzinfo=UTC), LONDON)
    with pytest.raises(TimeError, match="fold"):
        Timestamp.from_local(datetime(2026, 6, 1), LONDON, fold=2)
    with pytest.raises(TimeError, match="does not provide"):
        Timestamp.from_local(datetime(2026, 6, 1), _NoOffset())


def test_iso_round_trip_keeps_instant_and_offset() -> None:
    ts = Timestamp.from_local(datetime(2026, 6, 1, 12, 0), LONDON)
    text = ts.isoformat()
    assert text == "2026-06-01T12:00:00+01:00"
    back = Timestamp.from_iso(text)
    assert back == ts
    assert back.offset_minutes == 60


def test_from_iso_accepts_z_and_rejects_bad_input() -> None:
    assert Timestamp.from_iso("2026-06-01T12:00:00Z").offset_minutes == 0
    with pytest.raises(TimeError, match="not an ISO"):
        Timestamp.from_iso("yesterday")
    with pytest.raises(TimeError, match="naive"):
        Timestamp.from_iso("2026-06-01T12:00:00")
