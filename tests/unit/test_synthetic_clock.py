from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from isoglyc.testing.synthetic.clock import (
    ClockSegment,
    PumpClock,
    fixed_clock,
    follow_zone,
    set_back,
)

T0 = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
LONDON = ZoneInfo("Europe/London")


def test_segments_must_be_utc() -> None:
    with pytest.raises(ValueError, match="UTC"):
        ClockSegment(datetime(2026, 6, 1, 12, 0), 0)
    with pytest.raises(ValueError, match="UTC"):
        ClockSegment(datetime(2026, 6, 1, 12, 0, tzinfo=LONDON), 60)
    with pytest.raises(ValueError, match="at least one"):
        PumpClock([])


def test_a_fixed_clock_maps_both_ways() -> None:
    clock = fixed_clock(60, T0)
    local = clock.local(T0)
    assert local == datetime(2026, 6, 1, 13, 0)
    assert clock.to_utc(local) == T0
    assert clock.offset_at(T0 - timedelta(days=9)) == 60  # the first segment covers earlier times
    assert clock.segments[0].offset_minutes == 60


def test_set_back_repeats_a_stretch_of_wall_time_and_to_utc_returns_the_earliest() -> None:
    # The pump shows UTC+1 until 13:00 UTC (so 14:00 on the pump), then drops to UTC+0:01.
    clock = set_back(fixed_clock(60, T0), T0 + timedelta(hours=1), 59)
    repeated = datetime(2026, 6, 1, 13, 30)
    first = clock.to_utc(repeated)
    assert first == T0 + timedelta(minutes=30)  # 12:30 UTC, before the change
    second = T0 + timedelta(hours=1, minutes=29)  # 13:29 UTC, after it
    assert clock.local(second) == repeated  # the same wall time, a second time
    assert clock.local(T0 + timedelta(minutes=30)) == repeated
    assert clock.to_utc(datetime(2026, 6, 1, 14, 10)) == T0 + timedelta(hours=2, minutes=9)


def test_a_skipped_wall_time_has_no_instant() -> None:
    clock = set_back(fixed_clock(0, T0), T0 + timedelta(hours=1), -30)  # set forward 30 minutes
    assert clock.to_utc(datetime(2026, 6, 1, 13, 10)) is None


def test_set_back_shifts_later_segments_too() -> None:
    base = PumpClock([ClockSegment(T0, 0), ClockSegment(T0 + timedelta(days=2), 60)])
    shifted = set_back(base, T0 + timedelta(days=1), 10)
    assert [s.offset_minutes for s in shifted.segments] == [0, -10, 50]


def test_follow_zone_tracks_daylight_saving() -> None:
    start = datetime(2026, 3, 28, 0, 0, tzinfo=UTC)
    clock = follow_zone(LONDON, start, start + timedelta(days=3))
    assert [s.offset_minutes for s in clock.segments] == [0, 60]
    assert clock.segments[1].starts_at == datetime(2026, 3, 29, 1, 0, tzinfo=UTC)
    autumn = datetime(2026, 10, 24, 0, 0, tzinfo=UTC)
    back = follow_zone(LONDON, autumn, autumn + timedelta(days=3))
    assert [s.offset_minutes for s in back.segments] == [60, 0]
    with pytest.raises(ValueError, match="after start"):
        follow_zone(LONDON, start, start)
