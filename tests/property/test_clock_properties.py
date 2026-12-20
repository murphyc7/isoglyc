from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from hypothesis import given
from hypothesis import strategies as st

from isoglyc.ingest.clock import resolve_following_zone

#: (zone, instants at which its UTC offset changes). Includes a 30-minute change.
TRANSITIONS = [
    ("Europe/London", datetime(2026, 3, 29, 1, 0, tzinfo=UTC)),
    ("Europe/London", datetime(2026, 10, 25, 1, 0, tzinfo=UTC)),
    ("Europe/Dublin", datetime(2026, 10, 25, 1, 0, tzinfo=UTC)),
    ("America/New_York", datetime(2026, 3, 8, 7, 0, tzinfo=UTC)),
    ("America/New_York", datetime(2026, 11, 1, 6, 0, tzinfo=UTC)),
    ("Australia/Sydney", datetime(2026, 4, 4, 16, 0, tzinfo=UTC)),
    ("Australia/Sydney", datetime(2026, 10, 3, 16, 0, tzinfo=UTC)),
    ("Australia/Lord_Howe", datetime(2026, 4, 4, 15, 0, tzinfo=UTC)),
    ("Australia/Lord_Howe", datetime(2026, 10, 3, 15, 30, tzinfo=UTC)),
]


def offset(zone: ZoneInfo, instant: datetime) -> timedelta:
    return instant.astimezone(zone).utcoffset() or timedelta(0)


def test_the_listed_instants_really_are_clock_changes() -> None:
    for name, instant in TRANSITIONS:
        zone = ZoneInfo(name)
        before = offset(zone, instant - timedelta(minutes=1))
        assert before != offset(zone, instant), (name, instant)


@given(
    case=st.sampled_from(TRANSITIONS),
    lead_minutes=st.integers(min_value=1, max_value=600),
    cadence=st.sampled_from([1, 2, 5, 10, 15]),
    count=st.integers(min_value=130, max_value=300),
)
def test_instants_round_trip_through_wall_time_across_any_clock_change(
    case: tuple[str, datetime], lead_minutes: int, cadence: int, count: int
) -> None:
    name, change = case
    zone = ZoneInfo(name)
    start = change - timedelta(minutes=lead_minutes)
    instants = [start + timedelta(minutes=cadence * k) for k in range(count)]
    walls = [i.astimezone(zone).replace(tzinfo=None) for i in instants]
    result = resolve_following_zone(walls, zone)
    assert [s.utc for s in result.stamps] == instants
    assert [s.offset_minutes for s in result.stamps] == [
        round(offset(zone, i).total_seconds() / 60) for i in instants
    ]
    assert result.shifted == ()
