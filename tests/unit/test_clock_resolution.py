from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from isoglyc.core.errors import TimeError
from isoglyc.ingest.clock import resolve_following_zone
from isoglyc.testing.synthetic.carelink import CareLinkSpec, generate

LONDON = ZoneInfo("Europe/London")


def walls_for(instants: list[datetime], zone: ZoneInfo) -> list[datetime]:
    return [i.astimezone(zone).replace(tzinfo=None) for i in instants]


def run(start: datetime, minutes: int, step: int, zone: ZoneInfo = LONDON) -> list[datetime]:
    return [start + timedelta(minutes=step * k) for k in range(minutes // step)]


def test_normal_times_resolve_without_remarks() -> None:
    instants = run(datetime(2026, 6, 1, 12, 0, tzinfo=UTC), 120, 5)
    result = resolve_following_zone(walls_for(instants, LONDON), LONDON)
    assert [s.utc for s in result.stamps] == instants
    assert {s.offset_minutes for s in result.stamps} == {60}
    assert result.repeated == result.shifted == result.unexplained == ()


def test_the_repeated_autumn_hour_is_read_in_order() -> None:
    instants = run(datetime(2026, 10, 24, 23, 0, tzinfo=UTC), 300, 5)  # spans 01:00Z
    result = resolve_following_zone(walls_for(instants, LONDON), LONDON)
    assert [s.utc for s in result.stamps] == instants
    assert len(result.repeated) == 12
    assert result.unexplained == ()
    assert {s.offset_minutes for s in result.stamps} == {60, 0}


def test_the_skipped_spring_hour_never_appears_when_the_device_follows_the_zone() -> None:
    instants = run(datetime(2026, 3, 28, 23, 0, tzinfo=UTC), 300, 5)
    result = resolve_following_zone(walls_for(instants, LONDON), LONDON)
    assert [s.utc for s in result.stamps] == instants
    assert result.shifted == ()


def test_a_wall_time_that_never_existed_is_moved_forward_and_reported() -> None:
    walls = [
        datetime(2026, 3, 29, 0, 55),
        datetime(2026, 3, 29, 1, 30),
        datetime(2026, 3, 29, 2, 5),
    ]
    result = resolve_following_zone(walls, LONDON)
    assert result.shifted == (1,)
    assert result.stamps[1].utc == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    assert result.stamps[2].utc == datetime(2026, 3, 29, 1, 5, tzinfo=UTC)


def test_a_repeated_time_is_the_first_pass_unless_time_stepped_back_into_it() -> None:
    lone = [datetime(2026, 10, 25, 1, 30)]
    assert resolve_following_zone(lone, LONDON).stamps[0].offset_minutes == 60
    assert resolve_following_zone(lone, LONDON).repeated == ()


def test_a_file_that_starts_inside_the_repeated_hour_is_flagged_not_guessed_silently() -> None:
    # Starting at the moment the clocks go back, nothing earlier shows which pass this is.
    instants = run(datetime(2026, 10, 25, 1, 0, tzinfo=UTC), 30, 5)
    result = resolve_following_zone(walls_for(instants, LONDON), LONDON)
    assert result.ambiguous_start
    assert result.stamps[0].utc == instants[0] - timedelta(hours=1)  # the assumed first pass
    assert not resolve_following_zone([datetime(2026, 6, 1, 12, 0)], LONDON).ambiguous_start


def test_the_second_pass_ends_when_the_wall_time_leaves_the_repeated_hour() -> None:
    walls = [
        datetime(2026, 10, 25, 1, 50),
        datetime(2026, 10, 25, 1, 10),
        datetime(2026, 10, 25, 2, 10),
        datetime(2026, 10, 26, 1, 30),
    ]
    result = resolve_following_zone(walls, LONDON)
    assert result.repeated == (1,)
    assert [s.offset_minutes for s in result.stamps] == [60, 0, 0, 0]


def test_the_second_pass_flag_does_not_carry_over_to_a_later_repeated_hour() -> None:
    walls = [
        datetime(2026, 10, 25, 1, 50),
        datetime(2026, 10, 25, 1, 10),
        datetime(2026, 10, 25, 2, 10),
        datetime(2027, 10, 31, 1, 30),
    ]
    result = resolve_following_zone(walls, LONDON)
    assert result.repeated == (1,)
    assert result.stamps[3].offset_minutes == 60


def test_equal_wall_times_are_not_a_step_back() -> None:
    walls = [datetime(2026, 10, 25, 1, 30), datetime(2026, 10, 25, 1, 30)]
    result = resolve_following_zone(walls, LONDON)
    assert result.repeated == ()
    assert result.stamps[0].utc == result.stamps[1].utc


def test_an_hour_set_back_by_hand_is_reported_as_unexplained() -> None:
    # A pump left on summer time, then set back 59 minutes, in a file that follows the real
    # autumn change. The zone cannot explain the step, so the resolver says so.
    spec = CareLinkSpec(
        start=datetime(2026, 10, 24, tzinfo=UTC),
        days=3,
        set_back_minutes=59,
        set_back_after_days=1.5,
    )
    truth = generate(spec).truth
    walls = [truth.clock.local(utc) for utc, _ in truth.glucose]
    result = resolve_following_zone(walls, LONDON)
    assert len(result.unexplained) >= 1


def test_the_threshold_for_unexplained_steps_can_be_changed() -> None:
    walls = [datetime(2026, 6, 1, 12, 0), datetime(2026, 6, 1, 11, 40)]
    assert resolve_following_zone(walls, LONDON).unexplained == (1,)
    assert resolve_following_zone(walls, LONDON, min_backstep=timedelta(hours=1)).unexplained == ()


def test_a_pump_that_follows_the_zone_in_the_generator_is_recovered_exactly() -> None:
    for start in (datetime(2026, 10, 24, tzinfo=UTC), datetime(2026, 3, 28, tzinfo=UTC)):
        truth = generate(CareLinkSpec(start=start, days=3, pump_follows_dst=True)).truth
        walls = [truth.clock.local(utc) for utc, _ in truth.glucose]
        result = resolve_following_zone(walls, LONDON)
        assert [s.utc for s in result.stamps] == [utc for utc, _ in truth.glucose]
        assert result.unexplained == ()


def test_aware_times_and_empty_input_are_handled() -> None:
    with pytest.raises(TimeError, match="naive"):
        resolve_following_zone([datetime(2026, 6, 1, 12, 0, tzinfo=UTC)], LONDON)
    empty = resolve_following_zone([], LONDON)
    assert empty.stamps == ()
