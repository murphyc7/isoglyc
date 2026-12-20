from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from isoglyc.ingest.carelink_clock import ClockChange, locate_boundary, place

LONDON = ZoneInfo("Europe/London")
T0 = datetime(2026, 1, 10, 0, 0)  # naive, used as wall or as UTC depending on the test
FIVE = timedelta(minutes=5)


def stream(n: int, *, step: timedelta = FIVE) -> list[datetime]:
    """Wall times in file order (newest first)."""
    return [T0 + step * (n - 1 - k) for k in range(n)]


def with_change(newer: int, older: int, delta: timedelta) -> list[datetime]:
    """A newest-first stream whose older rows were on a clock ``delta`` behind the newer ones.

    ``delta`` is after minus before, so older rows read ``-delta`` ahead of where the new clock
    would put them.
    """
    newest_first = [T0 + FIVE * (older + newer - 1 - k) for k in range(newer)]
    oldest = [T0 + FIVE * (older - 1 - k) - delta for k in range(older)]
    return newest_first + oldest


def change_of(delta: timedelta) -> ClockChange:
    before = datetime(2026, 1, 1, 12, 0)
    return ClockChange(before, before + delta)


# ------------------------------------------------------------------- locate_boundary


@pytest.mark.parametrize("minutes", [-60, -59, -30, 15, 60, 90])
def test_the_boundary_is_found_for_set_backs_and_set_forwards(minutes: int) -> None:
    delta = timedelta(minutes=minutes)
    walls = with_change(newer=40, older=60, delta=delta)
    assert locate_boundary(walls, change_of(delta)) == 40


def test_the_search_continues_below_an_earlier_boundary() -> None:
    utc = true_series(300)
    offsets = [90] * 100 + [60] * 100 + [0] * 100
    walls = [utc[k].replace(tzinfo=None) + timedelta(minutes=offsets[k]) for k in range(300)]
    file_order = walls[::-1]
    assert locate_boundary(file_order, change_of(timedelta(minutes=-60))) == 100
    assert locate_boundary(file_order, change_of(timedelta(minutes=-30)), start=100) == 200


def test_no_boundary_when_nothing_looks_like_the_change() -> None:
    walls = stream(50)
    assert locate_boundary(walls, change_of(timedelta(minutes=-60))) is None


def test_no_boundary_when_two_steps_tie() -> None:
    delta = timedelta(minutes=-60)
    one = with_change(newer=10, older=10, delta=delta)
    # Repeat the same jump further down the stream, so two steps fit equally well.
    walls = one + [w - timedelta(hours=24) for w in one]
    assert locate_boundary(walls, change_of(delta)) is None


def test_no_boundary_in_a_stream_that_is_too_short_or_not_newest_first() -> None:
    delta = timedelta(minutes=-60)
    assert locate_boundary([], change_of(delta)) is None
    assert locate_boundary([T0], change_of(delta)) is None
    oldest_first = stream(30)[::-1]
    assert locate_boundary(oldest_first, change_of(delta)) is None


# ------------------------------------------------------------------------------ place


def true_series(n: int) -> list[datetime]:
    """Chronological true UTC instants, 5 minutes apart, in winter (London is UTC+0)."""
    return [datetime(2026, 1, 10, tzinfo=UTC) + FIVE * k for k in range(n)]


def test_one_change_is_undone_exactly() -> None:
    utc = true_series(300)

    def wall_of(k: int) -> datetime:
        return utc[k].replace(tzinfo=None) + timedelta(minutes=60 if k < 200 else 0)

    change_at = utc[200] - timedelta(minutes=2)
    change = ClockChange(
        before=change_at.replace(tzinfo=None) + timedelta(minutes=60),
        after=change_at.replace(tzinfo=None),
    )
    walls = [wall_of(k) for k in reversed(range(300))]
    result = place(walls, [change], [100], LONDON)
    assert [s.utc for s in result.stamps] == [utc[k] for k in reversed(range(300))]
    assert {s.offset_minutes for s in result.stamps[:100]} == {0}
    assert {s.offset_minutes for s in result.stamps[100:]} == {60}


def test_two_changes_chain_through_the_middle_stretch() -> None:
    utc = true_series(300)
    offsets = [120] * 100 + [60] * 100 + [0] * 100
    walls = [utc[k].replace(tzinfo=None) + timedelta(minutes=offsets[k]) for k in range(300)]
    c2 = utc[100] - timedelta(minutes=2)
    c1 = utc[200] - timedelta(minutes=2)

    def naive(t: datetime, minutes: int) -> datetime:
        return t.replace(tzinfo=None) + timedelta(minutes=minutes)

    changes = [
        ClockChange(naive(c1, 60), naive(c1, 0)),
        ClockChange(naive(c2, 120), naive(c2, 60)),
    ]
    result = place(walls[::-1], changes, [100, 200], LONDON)
    assert [s.utc for s in result.stamps] == [utc[k] for k in reversed(range(300))]
    assert [s.offset_minutes for s in result.stamps[::100]] == [0, 60, 120]


def test_a_change_with_seconds_keeps_the_instant_exact() -> None:
    utc = true_series(20)
    offset = timedelta(minutes=59, seconds=30)
    walls = [utc[k].replace(tzinfo=None) + (offset if k < 10 else timedelta(0)) for k in range(20)]
    c = utc[10] - timedelta(minutes=2)
    change = ClockChange(c.replace(tzinfo=None) + offset, c.replace(tzinfo=None))
    result = place(walls[::-1], [change], [10], LONDON)
    assert [s.utc for s in result.stamps] == [utc[k] for k in reversed(range(20))]
    assert result.stamps[-1].offset_minutes == 60  # rounded; the instant is not


def test_with_no_changes_the_zone_is_followed_and_reported() -> None:
    walls = [datetime(2026, 3, 29, 2, 0) - FIVE * k for k in range(4)]
    result = place(walls, [], [], LONDON)
    assert len(result.stamps) == 4
    assert result.newest.shifted == (0, 1, 2)  # 01:00 to 01:59 never happened


def test_a_change_at_the_newest_row_leaves_nothing_for_the_zone_stretch() -> None:
    utc = true_series(10)
    walls = [utc[k].replace(tzinfo=None) + timedelta(minutes=60) for k in range(10)]
    c = utc[9] + timedelta(minutes=2)
    change = ClockChange(c.replace(tzinfo=None) + timedelta(minutes=60), c.replace(tzinfo=None))
    result = place(walls[::-1], [change], [0], LONDON)
    assert [s.utc for s in result.stamps] == [utc[k] for k in reversed(range(10))]


def test_place_rejects_inconsistent_boundaries() -> None:
    walls = stream(10)
    change = change_of(timedelta(minutes=-60))
    with pytest.raises(ValueError, match="one to one"):
        place(walls, [change], [], LONDON)
    with pytest.raises(ValueError, match="one to one"):
        place(walls, [change, change], [5, 5], LONDON)
    with pytest.raises(ValueError, match="outside"):
        place(walls, [change], [11], LONDON)
