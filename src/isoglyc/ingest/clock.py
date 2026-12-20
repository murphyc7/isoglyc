"""Turning wall-clock times from a device that follows a time zone into instants.

Exports usually record local time with no offset. Daylight saving makes that ambiguous: when
clocks go back one hour, every wall time in that hour happens twice, and when they go
forward, one hour never happens. A sequence in true chronological order tells the two
passes apart, because the wall time steps backwards when the second pass starts.

This module assumes the device follows the zone. Devices whose clocks are set by hand
(including by an odd number of minutes) need a different resolver, which sits beside this one
in the importer that needs it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from isoglyc.core.errors import TimeError
from isoglyc.core.timestamps import Timestamp

#: A drop in time bigger than this that the zone does not explain is reported.
DEFAULT_MIN_BACKSTEP = timedelta(minutes=10)

_Kind = Literal["normal", "ambiguous", "nonexistent"]


@dataclass(frozen=True, slots=True)
class ClockResolution:
    """Instants for a chronological run of wall times, and what was unusual about them."""

    stamps: tuple[Timestamp, ...]
    #: Rows read as the second occurrence of a repeated wall time.
    repeated: tuple[int, ...]
    #: Rows whose wall time never existed, moved forward by the size of the clock change.
    shifted: tuple[int, ...]
    #: Rows after which time still ran backwards by at least ``min_backstep``, which the
    #: zone's daylight saving cannot explain (for example a clock set back by hand).
    unexplained: tuple[int, ...]
    #: True when the first reading is in a repeated hour. Nothing earlier shows which pass it
    #: belongs to, so the first occurrence was assumed.
    ambiguous_start: bool = False


def _classify(local: datetime, zone: ZoneInfo) -> _Kind:
    first = local.replace(tzinfo=zone, fold=0).utcoffset() or timedelta(0)
    second = local.replace(tzinfo=zone, fold=1).utcoffset() or timedelta(0)
    if first == second:
        return "normal"
    return "ambiguous" if first > second else "nonexistent"


def resolve_following_zone(
    walls: Sequence[datetime],
    zone: ZoneInfo,
    *,
    min_backstep: timedelta = DEFAULT_MIN_BACKSTEP,
) -> ClockResolution:
    """Resolve naive wall times, given in true chronological order, to instants in ``zone``.

    A repeated wall time is read as its first occurrence unless time has stepped backwards
    into it, which marks the second pass. This needs readings closer together than the clock
    change: with one reading an hour apart, the step back to a repeated hour cannot be seen.
    """
    stamps: list[Timestamp] = []
    repeated: list[int] = []
    shifted: list[int] = []
    second_pass = False
    ambiguous_start = False
    previous: datetime | None = None
    for index, wall in enumerate(walls):
        if wall.tzinfo is not None:
            raise TimeError("wall times must be naive")
        kind = _classify(wall, zone)
        if index == 0:
            ambiguous_start = kind == "ambiguous"
        if kind == "ambiguous" and previous is not None and wall < previous:
            second_pass = True
        if kind != "ambiguous":
            second_pass = False
        if kind == "nonexistent":
            shifted.append(index)
            stamps.append(Timestamp.from_aware(wall.replace(tzinfo=zone, fold=0)))
        elif kind == "ambiguous":
            if second_pass:
                repeated.append(index)
            stamps.append(Timestamp.from_local(wall, zone, fold=int(second_pass)))
        else:
            stamps.append(Timestamp.from_local(wall, zone))
        previous = wall
    unexplained = tuple(
        i for i in range(1, len(stamps)) if stamps[i - 1].utc - stamps[i].utc >= min_backstep
    )
    return ClockResolution(
        tuple(stamps), tuple(repeated), tuple(shifted), unexplained, ambiguous_start
    )
